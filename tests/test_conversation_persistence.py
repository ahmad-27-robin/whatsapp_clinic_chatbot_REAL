from bot.repositories import SupabaseRepository


class Response:
    def __init__(self, data):
        self.data = data


class UniqueViolation(Exception):
    code = "23505"


class FakeConversationTable:
    def __init__(self, rows=None, insert_error=None):
        self.rows = list(rows or [])
        self.insert_error = insert_error
        self.operations = []
        self._operation = None
        self._filters = {}
        self._payload = None

    def select(self, *_args):
        self._operation = "select"
        self._filters = {}
        self.operations.append("select")
        return self

    def eq(self, column, value):
        self._filters[column] = value
        return self

    def limit(self, _limit):
        return self

    def insert(self, values):
        self._operation = "insert"
        self._payload = values
        self.operations.append("insert")
        return self

    def update(self, values):
        self._operation = "update"
        self._payload = values
        self.operations.append("update")
        return self

    def upsert(self, *_args, **_kwargs):
        raise AssertionError("Conversation retrieval must not use upsert")

    def execute(self):
        if self._operation == "select":
            matches = [
                row for row in self.rows
                if all(row.get(key) == value for key, value in self._filters.items())
            ]
            return Response(matches[:1])

        if self._operation == "insert":
            if self.insert_error:
                # Simulate another request creating the conversation first.
                self.rows.append({
                    "id": "conversation-raced",
                    **self._payload,
                    "pending_booking": {
                        "hold_id": "hold-live",
                        "selected_slot_id": "general consultation:slot",
                    },
                    "active_appointment_id": "appointment-live",
                    "handoff_status": "requested",
                })
                raise self.insert_error
            row = {
                "id": "conversation-new",
                **self._payload,
                "pending_booking": {},
                "active_appointment_id": None,
                "handoff_status": "none",
            }
            self.rows.append(row)
            return Response([row])

        if self._operation == "update":
            row = next(
                (item for item in self.rows if item.get("id") == self._filters.get("id")),
                None,
            )
            if row:
                row.update(self._payload)
                return Response([row])
            return Response([])

        raise AssertionError(f"Unexpected operation: {self._operation}")


class FakeSupabaseClient:
    def __init__(self, table):
        self.conversations = table

    def table(self, name):
        assert name == "conversations"
        return self.conversations


def _repository(table):
    repository = SupabaseRepository.__new__(SupabaseRepository)
    repository.client = FakeSupabaseClient(table)
    repository.clinic_id = "clinic-a"
    return repository


def test_existing_conversation_state_is_not_touched_on_new_inbound_message():
    existing = {
        "id": "conversation-1",
        "clinic_id": "clinic-a",
        "phone_number": "+100",
        "patient_id": "patient-1",
        "pending_booking": {"hold_id": "hold-1", "status": "slot_held"},
        "active_appointment_id": "appointment-1",
        "handoff_status": "requested",
    }
    table = FakeConversationTable([existing])

    result = _repository(table).get_or_create_conversation("+100", "patient-1")

    assert result == existing
    assert table.operations == ["select"]
    assert result["pending_booking"]["hold_id"] == "hold-1"
    assert result["active_appointment_id"] == "appointment-1"
    assert result["handoff_status"] == "requested"


def test_concurrent_first_messages_re_read_winning_conversation_without_resetting_state():
    table = FakeConversationTable(insert_error=UniqueViolation("duplicate conversation"))

    result = _repository(table).get_or_create_conversation("+100", "patient-1")

    assert table.operations == ["select", "insert", "select"]
    assert result["id"] == "conversation-raced"
    assert result["pending_booking"]["hold_id"] == "hold-live"
    assert result["active_appointment_id"] == "appointment-live"
    assert result["handoff_status"] == "requested"
