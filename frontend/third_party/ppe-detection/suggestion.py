from typing import Dict
from openai import OpenAI
from dotenv import load_dotenv
import os

# Load environment variables
load_dotenv()


def generate_safety_suggestions(
    metrics: Dict[str, int],
    percentages: Dict[str, float],
    api_key: str = None,
    model: str = "gpt-4o-mini",
    max_tokens: int = 300,
    temperature: float = 0.3
) -> str:
    """
    Generate AI-based PPE compliance suggestions.
    
    Args:
        metrics: Detection counts by label
        percentages: Non-compliance rates
        api_key: OpenAI API key (defaults to OPENAI_API_KEY env var)
        model: OpenAI model to use
        max_tokens: Maximum tokens for response
        temperature: Model temperature (lower = more focused)
        
    Returns:
        AI-generated safety recommendations
    """
    # Get API key
    api_key = api_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OpenAI API key not found. Set OPENAI_API_KEY environment variable.")
    
    # Build prompt
    prompt = f"""You are a workplace safety expert. Analyze PPE compliance metrics and generate clear recommendations.

Metrics (counts):
{metrics}

Violation percentages:
{percentages}

Your task:
- Identify biggest safety risks (NO-Mask, NO-Hardhat, NO-Vest)
- Suggest actionable solutions (training, logistics, equipment changes)
- Keep language simple, direct, professional
- Give 3–5 recommendations as bullet points
- Do NOT mention AI"""
    
    # Generate suggestions
    try:
        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            temperature=temperature
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        return f"Error generating suggestions: {str(e)}"