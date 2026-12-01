"""The language model behind Buddy's answers.

One OpenAI-compatible client for the whole app, configured from the
environment (see config.py), so the provider or model can be changed
without touching the code that uses it.
"""
from openai import OpenAI

from config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

client = OpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)
MODEL = LLM_MODEL
