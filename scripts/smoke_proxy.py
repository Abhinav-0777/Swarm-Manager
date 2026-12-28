import os
import httpx

from dotenv import load_dotenv
from src.swarm_manager.utils import load_config


load_dotenv(".env.agent3")

config = load_config()

url = "http://127.0.0.1:9000/v1/chat/completions"

TOKEN = os.environ["AGENT3-TOKEN"]
headers = {"Authorization": F"Bearer {TOKEN}"}

body = {
    "model": 'openai/gpt-oss-20b',
    "messages": [{
        "role": "user",
        "content": input("You: ")
    }],
    "max_completion_tokens": 700
}

r = httpx.post(url=url, json=body, headers=headers, timeout=60)

if r.status_code == 200:
    print("AI:", r.json()["choices"][0]["message"]["content"])
else:
    print(f"Status code: {r.status_code}\nError message: {r.text}")
