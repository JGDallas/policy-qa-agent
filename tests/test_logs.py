import json
import logging

from policyqa.logs import JsonFormatter


def test_extra_fields_become_top_level_json_keys():
    record = logging.makeLogRecord(
        {"name": "policyqa.test", "levelname": "INFO", "msg": "fetched", "doc_id": "abc"}
    )
    entry = json.loads(JsonFormatter().format(record))
    assert entry["event"] == "fetched"
    assert entry["level"] == "INFO"
    assert entry["doc_id"] == "abc"
    assert "ts" in entry
