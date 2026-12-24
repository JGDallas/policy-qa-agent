import json
import logging
import sys
from collections.abc import Iterator

import pytest

from policyqa.logs import JsonFormatter, configure_logging, get_logger


@pytest.fixture
def root_logger() -> Iterator[logging.Logger]:
    """The root logger, put back as it was: configure_logging replaces its handlers."""
    root, ours = logging.getLogger(), logging.getLogger("policyqa")
    handlers, levels = root.handlers, (root.level, ours.level)
    yield root
    root.handlers = handlers
    root.setLevel(levels[0])
    ours.setLevel(levels[1])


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


def test_debug_is_for_this_projects_code_only(root_logger, capsys):
    """At debug the Anthropic SDK logs whole requests, and with them the question."""
    configure_logging("DEBUG")
    logging.getLogger("anthropic._base_client").debug("Request options: may a visitor stay?")
    logging.getLogger("anthropic._base_client").warning("retrying")
    get_logger("policyqa.answer").debug("ours")

    events = [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()]
    assert events == ["retrying", "ours"]


def test_a_level_above_info_is_for_every_library(root_logger, capsys):
    configure_logging("WARNING")
    logging.getLogger("httpx").info("HTTP Request")
    get_logger("policyqa.answer").info("ours")

    assert capsys.readouterr().out == ""
