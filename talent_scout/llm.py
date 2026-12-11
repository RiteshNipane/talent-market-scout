import json
from langchain.chat_models import init_chat_model
from langchain_openai import ChatOpenAI

from .config import settings


def model_for(tier, max_tokens):
    config = settings()
    # Responses supports the same function-call history in the CLI and the UI.
    options = (
        {"use_responses_api": True, "reasoning_effort": "low"}
        if config["provider"] == "openai"
        else {}
    )
    model = init_chat_model(
        config[tier],
        model_provider=config["provider"],
        max_tokens=max_tokens,
        timeout=60,
        max_retries=1,
        **options,
    )
    return model


def structured(model, schema, instruction, data):
    messages = [("system", instruction), ("human", json.dumps(data, ensure_ascii=False))]
    # Tool arguments are validated by Pydantic, including our optional metadata dictionaries.
    options = (
        {"method": "function_calling", "strict": False} if isinstance(model, ChatOpenAI) else {}
    )
    return model.with_structured_output(schema, **options).invoke(messages)
