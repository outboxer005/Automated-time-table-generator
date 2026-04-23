import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

API_KEY = "AIzaSyCtWlqJGXP4kf5lC0WekUJIM7_rBl2eQ14"
url = f"https://generativelanguage.googleapis.com/v1/models/gemini-1.5-flash:generateContent?key={API_KEY}"

payload = {
    "contents": [{
        "parts": [{"text": "hello"}]
    }]
}

data = json.dumps(payload).encode("utf-8")
headers = {"Content-Type": "application/json"}

print(f"Testing raw API request to Gemini...")
request = Request(url, data=data, headers=headers)
try:
    with urlopen(request, timeout=10) as response:
        resp_data = json.loads(response.read().decode("utf-8"))
        print("Success!")
        print(json.dumps(resp_data, indent=2))
except HTTPError as e:
    print(f"HTTP Error: {e.code} {e.reason}")
    print(e.read().decode("utf-8"))
except URLError as e:
    print(f"URL Error: {e.reason}")
except Exception as e:
    print(f"Other Error: {e}")
