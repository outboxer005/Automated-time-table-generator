import sys
import os

# Add src to path
sys.path.append(os.path.join(os.getcwd(), 'src'))

try:
    from gemini_ai import chat_with_gemini
    
    print("Testing Gemini API key...")
    response = chat_with_gemini(
        system_prompt="You are a helpful assistant. Keep it very short.",
        user_prompt="Say 'API is working!' if you can read this."
    )
    print(f"Response: {response}")
except Exception as e:
    print(f"Error: {e}")
