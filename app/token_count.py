import time
import uuid

from langchain_core.messages import AIMessage, HumanMessage

from app.agent import graph

QUESTIONS = [  # question, text the right answer should contain
    ("How many days of privilege leave do I get each year?", "18"),
    ("How do I encash my unused leave?", "HR-15"),
    ("How many weeks of maternity leave do I get?", "26"),
    ("How long is the probation period?", "6 months"),
    ("What is the notice period after confirmation for level L5?", "90"),
    ("And for L3?", "60"),
    ("And during probation?", "15"),
]

config = {
    "configurable": {"thread_id": f"token-test-{uuid.uuid4()}", "visibility": ["all"]}
}
total_in = total_out = 0

for n, (question, expected) in enumerate(QUESTIONS, start=1):
    messages = graph.invoke({"messages": [HumanMessage(content=question)]}, config)[
        "messages"
    ]
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    calls = [m for m in messages[start:] if isinstance(m, AIMessage)]
    tokens_in = sum((m.usage_metadata or {}).get("input_tokens", 0) for m in calls)
    tokens_out = sum((m.usage_metadata or {}).get("output_tokens", 0) for m in calls)
    total_in += tokens_in
    total_out += tokens_out
    check = "ok" if expected in messages[-1].content else "CHECK ANSWER"
    print(f"Q{n}: calls={len(calls)} in={tokens_in} out={tokens_out} {check}")
    if n < len(QUESTIONS):
        time.sleep(15)  # stay under the free Gemini limit

print(f"TOTAL in={total_in} out={total_out}")
