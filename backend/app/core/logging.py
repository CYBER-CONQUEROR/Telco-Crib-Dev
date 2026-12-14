import json
import logging

logger = logging.getLogger("telcocrib")


def setup_logging(level: str):
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
    logging.getLogger("boto3").setLevel(logging.WARNING)
    logging.getLogger("botocore").setLevel(logging.WARNING)


def event(name: str, *, warning: bool = False):
    level = logging.WARNING if warning else logging.INFO
    logger.log(level, json.dumps({"event": name, "level": logging.getLevelName(level)}))
