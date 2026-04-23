import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

API_KEY = "AIzaSyCtWlqJGXP4kf5lC0WekUJIM7_rBl2eQ14"
url = f"https://generativelanguage.googleapis.com/v1beta/models?key={API_KEY}"

print(f"Listing models for Gemini API...")
request = Request(url)
try:
    with urlopen(request, timeout=10) as response:
        resp_data = json.loads(response.read().decode("utf-8"))
        print("Success!")
        for model in resp_data.get("models", []):
            if "flash" in model['name'].lower():
                print(f"- {model['name']}")
except HTTPError as e:
    print(f"HTTP Error: {e.code} {e.reason}")
    print(e.read().decode("utf-8"))
except URLError as e:
    print(f"URL Error: {e.reason}")
except Exception as e:
    print(f"Other Error: {e}")
