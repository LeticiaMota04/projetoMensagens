import queue
import Pyro5.api


@Pyro5.api.expose
class MessageListener:
    def __init__(self, incoming: queue.Queue):
        self._q = incoming

    @Pyro5.api.oneway
    def receive_message(self, from_: str, content: str, timestamp: str):
        self._q.put({"type": "message", "from": from_, "content": content, "ts": timestamp})

    @Pyro5.api.oneway
    def contact_status_changed(self, name: str, status: str):
        self._q.put({"type": "contact_status", "name": name, "status": status})
