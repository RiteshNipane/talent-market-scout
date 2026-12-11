import json
from langchain.chat_models import init_chat_model

from .config import settings


def model_for(tier, max_tokens):
    config = settings()
    model = init_chat_model(config[tier], model_provider=config["provider"],
                            max_tokens=max_tokens, timeout=60, max_retries=1)
    return model


def structured(model, schema, instruction, data):
    messages = [("system", instruction), ("human", json.dumps(data, ensure_ascii=False))]
    return model.with_structured_output(schema).invoke(messages)
