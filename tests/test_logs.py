import json
import logging
import sys
from collections.abc import Iterator

import pytest

from policyqa.logs import JsonFormatter, configure_logging


@pytest.fixture
def root_logger() -> Iterator[logging.Logger]:
    """The root logger, put back as it was: configure_logging replaces its handlers."""
    root = logging.getLogger()
    handlers, level = root.handlers, root.level
    yield root
    root.handlers = handlers
    root.setLevel(level)


def test_extra_fields_become_top_level_json_keys():
    record = logging.makeLogRecord(
        {"name": "policyqa.test", "levelname": "INFO", "msg": "fetched", "doc_id": "abc"}
    )
    entry = json.loads(JsonFormatter().format(record))
    assert entry["event"] == "fetched"
    assert entry["level"] == "INFO"
    assert entry["doc_id"] == "abc"
    assert "ts" in entry


def test_the_service_logs_to_stdout(root_logger, capsys):
    configure_logging("INFO")
    logging.getLogger("policyqa.test").info("fetched")
    out, err = capsys.readouterr()
    assert json.loads(out)["event"] == "fetched"
    assert err == ""


def test_a_command_can_log_to_stderr_so_its_stdout_holds_only_the_result(root_logger, capsys):
    configure_logging("INFO", sys.stderr)
    logging.getLogger("policyqa.test").info("fetched")
    out, err = capsys.readouterr()
    assert out == ""
    assert json.loads(err)["event"] == "fetched"
