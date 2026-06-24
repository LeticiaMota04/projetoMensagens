import sys
import json
import threading
import datetime
from pathlib import Path

_root = Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

import Pyro5.server
import Pyro5.api
import pika

from shared.pyro_config import HOST, PORT, OBJECT_ID

CONTACTS_FILE = _root / "contacts.json"


# ------------------------------------------------------------------ #
# Gerenciador de conexão RabbitMQ (conexão persistente reutilizada)  #
# ------------------------------------------------------------------ #

class RabbitMQManager:
    """Mantém uma única conexão/canal com o RabbitMQ, reconectando se necessário."""

    def __init__(self):
        self._lock = threading.Lock()
        self._conn = None
        self._ch = None

    def _ensure(self):
        if self._conn is None or self._conn.is_closed:
            params = pika.ConnectionParameters(
                host="localhost",
                heartbeat=600,
                blocked_connection_timeout=300,
            )
            self._conn = pika.BlockingConnection(params)
            self._ch = self._conn.channel()
        elif self._ch is None or self._ch.is_closed:
            self._ch = self._conn.channel()

    def create_queue(self, name: str):
        with self._lock:
            try:
                self._ensure()
                self._ch.queue_declare(queue=name, durable=True)
            except Exception as e:
                print(f"[AVISO] Erro ao criar fila '{name}': {e}")
                self._conn = None

    def publish(self, to: str, payload: dict):
        with self._lock:
            try:
                self._ensure()
                self._ch.queue_declare(queue=to, durable=True)
                self._ch.basic_publish(
                    exchange="",
                    routing_key=to,
                    body=json.dumps(payload),
                    properties=pika.BasicProperties(delivery_mode=2),
                )
            except Exception as e:
                print(f"[AVISO] Erro ao publicar para '{to}': {e}")
                self._conn = None

    def drain(self, name: str) -> list:
        messages = []
        with self._lock:
            try:
                self._ensure()
                self._ch.queue_declare(queue=name, durable=True)
                while True:
                    method, _, body = self._ch.basic_get(name, auto_ack=True)
                    if method is None:
                        break
                    messages.append(json.loads(body))
            except Exception as e:
                print(f"[AVISO] Erro ao drenar fila '{name}': {e}")
                self._conn = None
        return messages


# ------------------------------------------------------------------ #
# Helper de callback Pyro5                                            #
# ------------------------------------------------------------------ #

def _invoke_listener(listener, method_name: str, **kwargs):
    claim = getattr(listener, "_pyroClaimOwnership", None)
    if callable(claim):
        claim()
    getattr(listener, method_name)(**kwargs)


# ------------------------------------------------------------------ #
# Serviço RPC principal                                               #
# ------------------------------------------------------------------ #

@Pyro5.server.expose
class MessageService:
    def __init__(self):
        self._lock = threading.Lock()
        self._mq = RabbitMQManager()
        self._listener_store: dict = {}  # nome → proxy listener mais recente
        self._online: set = set()        # nomes dos clientes atualmente online
        self._registered: set = set()
        self._contacts: dict = {}        # nome → set de nomes de contatos
        self._load_contacts()
        self._restore_queues()

    # ------------------------------------------------------------------ #
    # API pública (chamada via RPC pelos clientes)                        #
    # ------------------------------------------------------------------ #

    def register(self, name: str, listener) -> dict:
        with self._lock:
            self._listener_store[name] = listener
            self._online.discard(name)
            is_new = name not in self._registered
            if is_new:
                self._registered.add(name)
                if name not in self._contacts:
                    self._contacts[name] = set()
                self._save_contacts()

        if is_new:
            self._mq.create_queue(name)
            print(f"[+] Novo cliente: '{name}' — fila criada no RabbitMQ")
        else:
            print(f"[~] Reconectado: '{name}'")

        return {"status": "ok"}

    def set_status(self, name: str, status: str) -> dict:
        with self._lock:
            if status == "online":
                self._online.add(name)
            else:
                self._online.discard(name)
            listener = self._listener_store.get(name)
            watchers = self._get_watchers_locked(name)

        print(f"[~] '{name}' agora está {status.upper()}")

        if status == "online" and listener:
            self._deliver_pending(name, listener)

        self._notify_watchers_status(name, status, watchers)
        return {"status": "ok"}

    def send_message(self, sender: str, to: str, content: str) -> dict:
        timestamp = datetime.datetime.now().strftime("%H:%M")

        with self._lock:
            is_online = to in self._online
            listener = self._listener_store.get(to) if is_online else None

        if is_online and listener:
            try:
                _invoke_listener(listener, "receive_message",
                                 from_=sender, content=content, timestamp=timestamp)
                print(f"[→] '{sender}' → '{to}' (entrega direta)")
                return {"status": "ok", "delivered": True}
            except Exception as e:
                print(f"[!] Falha ao entregar para '{to}': {e}")
                with self._lock:
                    self._online.discard(to)

        self._mq.publish(to, {"from": sender, "content": content, "timestamp": timestamp})
        print(f"[↗] '{sender}' → '{to}' (enfileirado no RabbitMQ)")
        return {"status": "ok", "delivered": False}

    def add_contact(self, name: str, contact: str) -> dict:
        with self._lock:
            if name not in self._contacts:
                self._contacts[name] = set()
            self._contacts[name].add(contact)
            self._save_contacts()
        print(f"[+] '{name}' adicionou '{contact}'")
        return {"status": "ok"}

    def remove_contact(self, name: str, contact: str) -> dict:
        with self._lock:
            if name in self._contacts:
                self._contacts[name].discard(contact)
                self._save_contacts()
        print(f"[-] '{name}' removeu '{contact}'")
        return {"status": "ok"}

    def get_contacts(self, name: str) -> list:
        with self._lock:
            names = list(self._contacts.get(name, set()))
            online_set = set(self._online)
        return [{"name": n, "online": n in online_set} for n in names]

    # ------------------------------------------------------------------ #
    # Métodos internos                                                    #
    # ------------------------------------------------------------------ #

    def _get_watchers_locked(self, name: str) -> list:
        return [
            c for c, clist in self._contacts.items()
            if name in clist and c in self._online and c != name
        ]

    def _deliver_pending(self, name: str, listener):
        pending = self._mq.drain(name)
        for msg in pending:
            try:
                _invoke_listener(listener, "receive_message",
                                 from_=msg["from"], content=msg["content"],
                                 timestamp=msg["timestamp"])
            except Exception as e:
                print(f"[!] Falha ao entregar pendente para '{name}': {e}")
        if pending:
            print(f"[✓] {len(pending)} mensagem(ns) pendente(s) entregue(s) para '{name}'")

    def _notify_watchers_status(self, name: str, status: str, watchers: list):
        for watcher in watchers:
            with self._lock:
                is_online = watcher in self._online
                listener = self._listener_store.get(watcher) if is_online else None
            if listener:
                try:
                    _invoke_listener(listener, "contact_status_changed",
                                     name=name, status=status)
                except Exception as e:
                    print(f"[!] Falha ao notificar '{watcher}': {e}")
                    with self._lock:
                        self._online.discard(watcher)

    # ------------------------------------------------------------------ #
    # Persistência de contatos                                            #
    # ------------------------------------------------------------------ #

    def _load_contacts(self):
        if CONTACTS_FILE.exists():
            data = json.loads(CONTACTS_FILE.read_text(encoding="utf-8"))
            self._contacts = {k: set(v) for k, v in data.items()}
            self._registered = set(self._contacts.keys())
        else:
            self._contacts = {}
            self._registered = set()

    def _save_contacts(self):
        data = {k: list(v) for k, v in self._contacts.items()}
        CONTACTS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _restore_queues(self):
        for name in list(self._registered):
            self._mq.create_queue(name)


# ------------------------------------------------------------------ #
# Ponto de entrada                                                    #
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    print(f"Iniciando servidor em {HOST}:{PORT} ...")
    service = MessageService()
    daemon = Pyro5.server.Daemon(host=HOST, port=PORT)
    uri = daemon.register(service, OBJECT_ID)
    print(f"Servidor disponível: {uri}")
    print("Aguardando conexões... (Ctrl+C para encerrar)\n")
    daemon.requestLoop()
