import json
from urllib.request import Request, urlopen

url = "http://localhost:11434/api/tags"

try:
    with urlopen(Request(url), timeout=5) as response:
        data = json.loads(response.read().decode("utf-8"))
        print("Ollama is CONNECTED")
        print("Available models:")
        for model in data.get("models", []):
            print(f"- {model['name']}")
except Exception as e:
    print(f"Ollama connection FAILED: {e}")
