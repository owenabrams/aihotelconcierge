"""Safety rules for client- and agent-visible FAQ content."""

EDIT_MARKER = "[EDIT ME]"


def is_client_safe_faq(row: object) -> bool:
    """Return whether an active FAQ row is ready to expose outside admin.

    Starter rows intentionally containing ``[EDIT ME]`` are an operator-facing
    drafting aid, never approved customer content.  Checking both fields keeps
    the rule robust if a marker is placed in a question during editing.
    """
    if isinstance(row, dict):
        question = row.get("question", "")
        answer = row.get("answer", "")
    else:
        question = getattr(row, "question", "")
        answer = getattr(row, "answer", "")
    return EDIT_MARKER not in str(question) and EDIT_MARKER not in str(answer)


__all__ = ["EDIT_MARKER", "is_client_safe_faq"]
