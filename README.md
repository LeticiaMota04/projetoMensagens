# Projeto 4 — Sistema de Mensagens com Controle Offline

Sistema de chat com suporte a mensagens offline usando **Pyro5 (RPC)** e **RabbitMQ (MOM)**.

---

## Pré-requisitos

- Python 3.10+
- Docker (para o RabbitMQ)

---

## Instalação

```bash
pip install -r requirements.txt
```

---

## Executando o projeto

### 1. Subir o RabbitMQ

```bash
docker run -d --name rabbitmq -p 5672:5672 rabbitmq:3
```

> Para parar: `docker stop rabbitmq`  
> Para reiniciar: `docker start rabbitmq`

---

### 2. Iniciar o servidor

```bash
python server/server.py
```

O servidor ficará aguardando conexões na porta **5005**.

---

### 3. Iniciar clientes (um por terminal)

```bash
python client/client.py
```

Ao abrir, será solicitado um **nome de contato**. Abra múltiplos terminais para simular vários usuários.

---

## Como usar

| Ação | Como fazer |
|---|---|
| Ficar online/offline | Clique no botão **ONLINE / OFFLINE** no topo |
| Adicionar contato | Clique em **+ Adicionar** e digite o nome |
| Remover contato | Selecione um contato e clique em **− Remover** |
| Enviar mensagem | Selecione um contato, escreva e pressione **Enter** ou **Enviar** |

---

## Comportamento offline

- Mensagens enviadas para um contato **offline** são armazenadas na fila RabbitMQ do destinatário.
- Ao ficar **online**, todas as mensagens pendentes são entregues automaticamente.

---

## Estrutura do projeto

```
projeto4/
├── server/
│   └── server.py        # Servidor RPC (Pyro5) + integração RabbitMQ
├── client/
│   ├── client.py        # Interface gráfica (Tkinter) + conexão RPC
│   └── listener.py      # Objeto de callback exposto ao servidor
├── shared/
│   ├── pyro_config.py   # Configurações de host/porta
│   └── contracts.py     # Constantes de tipos de mensagem
├── requirements.txt
└── README.md
```
