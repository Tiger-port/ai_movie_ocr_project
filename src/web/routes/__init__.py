from flask import current_app
from ..state import WebAppState


def get_state() -> WebAppState:
    return current_app.extensions["web_state"]
