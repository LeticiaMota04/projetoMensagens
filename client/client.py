import sys
import queue
import threading
import datetime
import tkinter as tk
from tkinter import scrolledtext, messagebox
from pathlib import Path

_root = Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

_client_dir = Path(__file__).resolve().parent
if str(_client_dir) not in sys.path:
    sys.path.insert(0, str(_client_dir))

import Pyro5.api
from shared.pyro_config import HOST, PORT, OBJECT_ID
from listener import MessageListener

BG_DARK  = "#1a252f"
BG_MID   = "#2c3e50"
BG_LIGHT = "#34495e"
FG       = "#ecf0f1"
GREEN    = "#27ae60"
RED      = "#e74c3c"
TEAL     = "#1abc9c"
UNREAD_FG = "#ff6b6b"   # vermelho para itens com mensagens não lidas


class ChatClient:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()

        self._name = self._custom_dialog(
            "Bem-vindo ao Chat", "Seu nome de contato:", confirm_text="Entrar"
        )
        if not self._name:
            self.root.destroy()
            sys.exit(0)

        self._status       = "offline"
        self._contacts: list = []       # [{"name": str, "online": bool}]
        self._selected: str | None = None
        self._conversations: dict = {}  # {contact_name: [{"from","content","ts"}]}
        self._unread: set  = set()      # nomes de contatos com msgs não lidas
        self._incoming     = queue.Queue()
        self._rpc_lock     = threading.Lock()   # Pyro5 proxy não é thread-safe
        self._service      = None
        self._listener_daemon = None

        self._build_ui()
        self._connect()

        self.root.deiconify()
        self.root.after(100, self._poll_events)
        self.root.mainloop()

    # ------------------------------------------------------------------ #
    # Conexão RPC                                                         #
    # ------------------------------------------------------------------ #

    def _connect(self):
        listener_obj = MessageListener(self._incoming)

        self._listener_daemon = Pyro5.api.Daemon(host="127.0.0.1", port=0)
        self._listener_daemon.register(listener_obj, "msg.listener")
        threading.Thread(
            target=self._listener_daemon.requestLoop, daemon=True
        ).start()

        uri = f"PYRO:{OBJECT_ID}@{HOST}:{PORT}"
        self._service = Pyro5.api.Proxy(uri)

        try:
            self._service.register(self._name, listener_obj)
        except Exception as e:
            messagebox.showerror(
                "Erro de conexão",
                f"Não foi possível conectar ao servidor.\n{e}",
            )
            self.root.destroy()
            sys.exit(1)

        contacts = self._service.get_contacts(self._name)
        self._contacts = contacts
        self._refresh_contacts()
        self.root.title(f"Chat — {self._name}")

    # ------------------------------------------------------------------ #
    # Helper: executa fn RPC em thread de fundo                          #
    # ------------------------------------------------------------------ #

    def _run_async(self, fn, on_done=None, on_error=None):
        """Executa fn() em background thread; chama on_done(result) na main thread."""
        def wrapper():
            try:
                with self._rpc_lock:
                    self._service._pyroClaimOwnership()
                    result = fn()
                if on_done:
                    self.root.after(0, lambda r=result: on_done(r))
            except Exception as e:
                if on_error:
                    self.root.after(0, lambda err=e: on_error(err))
                else:
                    self.root.after(
                        0, lambda err=e: messagebox.showerror("Erro", str(err))
                    )
        threading.Thread(target=wrapper, daemon=True).start()

    # ------------------------------------------------------------------ #
    # Diálogo customizado (tema escuro)                                   #
    # ------------------------------------------------------------------ #

    def _custom_dialog(self, title: str, prompt: str,
                       confirm_text: str = "Confirmar") -> str | None:
        result = [None]

        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.configure(bg=BG_MID)
        dialog.resizable(False, False)

        w, h = 380, 185
        sw = dialog.winfo_screenwidth()
        sh = dialog.winfo_screenheight()
        dialog.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

        # Barra de título personalizada
        tk.Label(
            dialog,
            text=f"  {title}",
            font=("Helvetica", 12, "bold"),
            bg=BG_DARK, fg=FG,
            anchor="w", pady=10,
        ).pack(fill="x")

        # Área de conteúdo
        content = tk.Frame(dialog, bg=BG_MID, padx=24, pady=12)
        content.pack(fill="both", expand=True)

        tk.Label(
            content,
            text=prompt,
            font=("Helvetica", 10),
            bg=BG_MID, fg=FG,
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        entry = tk.Entry(
            content,
            bg=BG_LIGHT, fg=FG,
            font=("Helvetica", 11),
            relief="flat",
            insertbackground=FG,
            highlightthickness=1,
            highlightbackground=BG_LIGHT,
            highlightcolor=TEAL,
        )
        entry.pack(fill="x", ipady=7)
        entry.focus_set()

        # Botões
        btn_frame = tk.Frame(dialog, bg=BG_MID, padx=24, pady=10)
        btn_frame.pack(fill="x")

        def confirm():
            text = entry.get().strip()
            if text:
                result[0] = text
            dialog.destroy()

        def cancel():
            dialog.destroy()

        entry.bind("<Return>", lambda _: confirm())
        entry.bind("<Escape>", lambda _: cancel())

        tk.Button(
            btn_frame, text="Cancelar",
            font=("Helvetica", 10),
            bg=BG_LIGHT, fg=FG,
            relief="flat", padx=14, pady=4,
            cursor="hand2",
            command=cancel,
        ).pack(side="right", padx=(8, 0))

        tk.Button(
            btn_frame, text=confirm_text,
            font=("Helvetica", 10, "bold"),
            bg=TEAL, fg="white",
            relief="flat", padx=14, pady=4,
            cursor="hand2",
            command=confirm,
        ).pack(side="right")

        # grab_set só funciona depois que a janela está renderizada
        dialog.update()
        dialog.grab_set()
        dialog.lift()
        dialog.focus_force()

        dialog.wait_window()
        return result[0]

    # ------------------------------------------------------------------ #
    # Interface gráfica                                                   #
    # ------------------------------------------------------------------ #

    def _build_ui(self):
        self.root.title(f"Chat — {self._name}")
        self.root.geometry("750x520")
        self.root.configure(bg=BG_DARK)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # ── Header ──────────────────────────────────────────────────────
        header = tk.Frame(self.root, bg=BG_MID, pady=6)
        header.pack(fill="x")

        tk.Label(
            header,
            text=f"  {self._name}",
            font=("Helvetica", 13, "bold"),
            bg=BG_MID, fg=FG,
        ).pack(side="left")

        self._status_btn = tk.Button(
            header,
            text="○  OFFLINE",
            font=("Helvetica", 10, "bold"),
            bg=RED, fg="white",
            relief="flat", padx=14, pady=4,
            cursor="hand2",
            command=self._toggle_status,
        )
        self._status_btn.pack(side="right", padx=12)

        # ── Painel principal ─────────────────────────────────────────────
        main = tk.Frame(self.root, bg=BG_DARK)
        main.pack(fill="both", expand=True)

        # Coluna esquerda: contatos
        left = tk.Frame(main, bg=BG_MID, width=190)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)

        tk.Label(
            left, text="Contatos",
            font=("Helvetica", 11, "bold"),
            bg=BG_MID, fg=FG, pady=8,
        ).pack(fill="x", padx=8)

        self._contacts_lb = tk.Listbox(
            left,
            bg=BG_LIGHT, fg=FG,
            font=("Helvetica", 10),
            selectbackground=TEAL, selectforeground="white",
            relief="flat", bd=0,
            activestyle="none",
            highlightthickness=0,
        )
        self._contacts_lb.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        self._contacts_lb.bind("<<ListboxSelect>>", self._select_contact)

        btn_frame = tk.Frame(left, bg=BG_MID)
        btn_frame.pack(fill="x", padx=6, pady=(0, 8))

        tk.Button(
            btn_frame, text="+ Adicionar",
            font=("Helvetica", 9),
            bg=GREEN, fg="white", relief="flat", cursor="hand2",
            command=self._add_contact,
        ).pack(side="left", padx=(0, 4), fill="x", expand=True)

        tk.Button(
            btn_frame, text="− Remover",
            font=("Helvetica", 9),
            bg=RED, fg="white", relief="flat", cursor="hand2",
            command=self._remove_contact,
        ).pack(side="left", fill="x", expand=True)

        # Coluna direita: chat
        right = tk.Frame(main, bg=BG_DARK)
        right.pack(side="left", fill="both", expand=True)

        self._chat_label = tk.Label(
            right,
            text="← Selecione um contato",
            font=("Helvetica", 11, "bold"),
            bg=BG_DARK, fg=FG,
            pady=7, anchor="w",
        )
        self._chat_label.pack(fill="x", padx=12)

        self._chat_area = scrolledtext.ScrolledText(
            right,
            state="disabled",
            bg="#0d1b2a", fg=FG,
            font=("Helvetica", 10),
            relief="flat", wrap="word",
            padx=6, pady=4,
        )
        self._chat_area.pack(fill="both", expand=True, padx=10, pady=(0, 4))

        input_frame = tk.Frame(right, bg=BG_DARK)
        input_frame.pack(fill="x", padx=10, pady=(0, 10))

        self._msg_entry = tk.Entry(
            input_frame,
            bg=BG_LIGHT, fg=FG,
            font=("Helvetica", 10),
            relief="flat", insertbackground=FG,
        )
        self._msg_entry.pack(side="left", fill="x", expand=True, ipady=7, padx=(0, 8))
        self._msg_entry.bind("<Return>", lambda _: self._send_message())

        tk.Button(
            input_frame, text="Enviar",
            font=("Helvetica", 10, "bold"),
            bg=TEAL, fg="white", relief="flat", padx=16, cursor="hand2",
            command=self._send_message,
        ).pack(side="right")

    # ------------------------------------------------------------------ #
    # Ações do usuário                                                    #
    # ------------------------------------------------------------------ #

    def _toggle_status(self):
        # Atualiza UI imediatamente e desabilita botão durante o RPC
        if self._status == "offline":
            self._status = "online"
            self._status_btn.config(text="●  ONLINE", bg=GREEN, state="disabled")
        else:
            self._status = "offline"
            self._status_btn.config(text="○  OFFLINE", bg=RED, state="disabled")

        new_status = self._status

        def do():
            self._service.set_status(self._name, new_status)
            return self._service.get_contacts(self._name)

        def done(contacts):
            self._contacts = contacts
            self._refresh_contacts()
            self._status_btn.config(state="normal")

        def err(e):
            messagebox.showerror("Erro", f"Falha ao mudar status.\n{e}")
            self._status_btn.config(state="normal")

        self._run_async(do, done, err)

    def _send_message(self):
        if not self._selected:
            messagebox.showwarning("Aviso", "Selecione um contato primeiro.")
            return
        content = self._msg_entry.get().strip()
        if not content:
            return
        if self._status == "offline":
            messagebox.showwarning(
                "Aviso", "Você está offline.\nFique ONLINE para enviar mensagens."
            )
            return

        # Exibe a mensagem na UI imediatamente (sem esperar o servidor)
        self._msg_entry.delete(0, "end")
        ts = datetime.datetime.now().strftime("%H:%M")
        self._store_message(self._selected, self._name, content, ts)
        self._refresh_chat()

        selected = self._selected

        def do():
            self._service.send_message(self._name, selected, content)

        self._run_async(do)

    def _add_contact(self):
        contact = self._custom_dialog(
            "Adicionar Contato", "Nome do contato:", confirm_text="Adicionar"
        )
        if not contact:
            return
        if contact == self._name:
            messagebox.showerror("Erro", "Você não pode se adicionar.")
            return

        def do():
            self._service.add_contact(self._name, contact)
            return self._service.get_contacts(self._name)

        def done(contacts):
            self._contacts = contacts
            self._refresh_contacts()

        self._run_async(do, done)

    def _remove_contact(self):
        sel = self._contacts_lb.curselection()
        if not sel:
            messagebox.showwarning("Aviso", "Selecione um contato para remover.")
            return
        idx = sel[0]
        if idx >= len(self._contacts):
            return
        contact = self._contacts[idx]["name"]
        if not messagebox.askyesno("Remover", f"Remover '{contact}' dos contatos?"):
            return

        def do():
            self._service.remove_contact(self._name, contact)
            return self._service.get_contacts(self._name)

        def done(contacts):
            self._contacts = contacts
            self._unread.discard(contact)
            if self._selected == contact:
                self._selected = None
                self._chat_label.config(text="← Selecione um contato")
                self._clear_chat()
            self._refresh_contacts()

        self._run_async(do, done)

    def _select_contact(self, _event=None):
        sel = self._contacts_lb.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(self._contacts):
            return
        self._selected = self._contacts[idx]["name"]
        self._unread.discard(self._selected)   # limpa indicador de não lido
        self._chat_label.config(text=f"Chat com:  {self._selected}")
        self._refresh_contacts()
        self._refresh_chat()

    # ------------------------------------------------------------------ #
    # Atualização da UI                                                   #
    # ------------------------------------------------------------------ #

    def _refresh_contacts(self):
        self._contacts_lb.delete(0, "end")
        for i, c in enumerate(self._contacts):
            status_dot = "●" if c["online"] else "○"
            has_unread = c["name"] in self._unread
            unread_mark = "  ●" if has_unread else ""
            self._contacts_lb.insert(
                "end", f"  {status_dot}  {c['name']}{unread_mark}"
            )
            if has_unread:
                # Bolinha vermelha: texto do item fica vermelho
                self._contacts_lb.itemconfig(i, fg=UNREAD_FG)

    def _refresh_chat(self):
        self._chat_area.config(state="normal")
        self._chat_area.delete("1.0", "end")
        if self._selected and self._selected in self._conversations:
            for msg in self._conversations[self._selected]:
                prefix = "Você" if msg["from"] == self._name else msg["from"]
                self._chat_area.insert("end", f"[{msg['ts']}] {prefix}: {msg['content']}\n")
        self._chat_area.config(state="disabled")
        self._chat_area.see("end")

    def _clear_chat(self):
        self._chat_area.config(state="normal")
        self._chat_area.delete("1.0", "end")
        self._chat_area.config(state="disabled")

    def _store_message(self, contact_key: str, from_: str, content: str, ts: str):
        if contact_key not in self._conversations:
            self._conversations[contact_key] = []
        self._conversations[contact_key].append(
            {"from": from_, "content": content, "ts": ts}
        )

    # ------------------------------------------------------------------ #
    # Handlers de eventos do servidor (callbacks recebidos via Pyro5)    #
    # ------------------------------------------------------------------ #

    def _on_message(self, event: dict):
        from_ = event["from"]
        self._store_message(from_, from_, event["content"], event["ts"])

        if self._selected == from_:
            # Contato já está aberto: exibe imediatamente, sem marcar como não lido
            self._refresh_chat()
        else:
            # Contato em segundo plano: marca bolinha vermelha
            self._unread.add(from_)
            self._refresh_contacts()

    def _on_contact_status(self, event: dict):
        name = event["name"]
        is_online = event["status"] == "online"
        for c in self._contacts:
            if c["name"] == name:
                c["online"] = is_online
                break
        self._refresh_contacts()

    def _poll_events(self):
        """Processa eventos da fila (callbacks do servidor) na thread principal."""
        try:
            while True:
                event = self._incoming.get_nowait()
                if event["type"] == "message":
                    self._on_message(event)
                elif event["type"] == "contact_status":
                    self._on_contact_status(event)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    # ------------------------------------------------------------------ #
    # Encerramento                                                        #
    # ------------------------------------------------------------------ #

    def _on_close(self):
        try:
            if self._status == "online" and self._service:
                self._service.set_status(self._name, "offline")
        except Exception:
            pass
        try:
            self._listener_daemon.shutdown()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    ChatClient()
