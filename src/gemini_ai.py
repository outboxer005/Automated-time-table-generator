import json
import time
from typing import Dict, List, Optional
from google import genai

# The user provided this key
DEFAULT_GEMINI_API_KEY = "AIzaSyCtWlqJGXP4kf5lC0WekUJIM7_rBl2eQ14"

def chat_with_gemini(
    *,
    api_key: str = DEFAULT_GEMINI_API_KEY,
    model: str = "gemini-3-flash-preview",
    user_prompt: str,
    system_prompt: str,
    timeout: float = 90.0,
    temperature: float = 0.2,
    max_retries: int = 5,
) -> str:
    """Call Google Gemini API via the official google-genai SDK with retry logic."""
    client = genai.Client(api_key=api_key)
    
    # Configure the generation config
    # Note: google-genai SDK uses different parameter names than the REST API
    config = {
        "temperature": temperature,
        "max_output_tokens": 4096,
        "system_instruction": system_prompt,
    }
    
    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=model,
                contents=user_prompt,
                config=config
            )
            
            if not response or not response.text:
                raise RuntimeError("Gemini returned no text content.")
                
            return response.text.strip()
            
        except Exception as error:
            error_str = str(error)
            # Check for rate limit (429) or overloaded (503)
            if ("429" in error_str or "503" in error_str or "rate limit" in error_str.lower()) and attempt < max_retries - 1:
                wait_time = 5 * (2 ** attempt)
                print(f"Gemini API Error (Attempt {attempt+1}/{max_retries}). Retrying in {wait_time}s... Error: {error_str[:100]}")
                time.sleep(wait_time)
                continue
            
            # For other errors, or if retries exhausted
            raise RuntimeError(f"Gemini API request failed: {error}")
            
    raise RuntimeError("Gemini API request failed after multiple retries due to rate limits or service unavailability.")
