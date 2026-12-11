from langgraph.types import interrupt


def clarify(state):
    # LangGraph replays this node on resume. Only build immutable payloads before the pause.
    questions = state["questions"]
    number = state.get("clarification_rounds", 0) + 1
    replies = interrupt({"kind": "clarification", "questions": questions, "round": number})
    if isinstance(replies, str):
        replies = [replies]
    if not isinstance(replies, list):
        raise ValueError("Resume clarification with a list of answers.")
    pairs = [
        {"question": q, "answer": str(replies[i]) if i < len(replies) else ""}
        for i, q in enumerate(questions)
    ]
    return {"answers": pairs, "clarification_rounds": number}
