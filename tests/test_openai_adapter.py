"""Exercise the real OpenAI SDK and LangChain adapter against an in-memory HTTP transport."""

import json

import httpx
from langchain_openai import ChatOpenAI

from talent_scout.llm import structured
from talent_scout.schemas import ParsedRequest
from talent_scout.tools.adzuna import make_search_tool


def test_responses_tool_call_and_structured_intake():
    def respond(request):
        assert request.url.path == "/v1/responses"
        payload = json.loads(request.content)
        tool = payload["tools"][0]
        if tool["name"] == "search_jobs":
            assert set(tool["parameters"]["properties"]) == {"title", "page"}
            assert not payload["parallel_tool_calls"]
            args = {"title": "Data analyst", "page": 1}
        else:
            assert tool["name"] == "ParsedRequest"
            args = {"role": "Data analyst", "location": "Bangalore", "country": "in"}
        return httpx.Response(
            200,
            json={
                "id": "resp_fixture",
                "object": "response",
                "created_at": 1,
                "model": payload["model"],
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "id": "fc_fixture",
                        "call_id": "call_fixture",
                        "status": "completed",
                        "name": tool["name"],
                        "arguments": json.dumps(args),
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        model = ChatOpenAI(
            model="gpt-6.2-sol",
            api_key="offline-test",
            http_client=client,
            use_responses_api=True,
            max_retries=0,
        )
        intake = structured(
            model, ParsedRequest, "Parse this request.", "Data analyst in Bangalore"
        )
        assert intake.country == "in"
        agent = model.bind_tools([make_search_tool()], parallel_tool_calls=False)
        assert agent.invoke("Fetch a page").tool_calls[0]["args"]["page"] == 1
