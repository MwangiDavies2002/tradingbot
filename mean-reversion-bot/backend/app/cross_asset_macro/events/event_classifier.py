from typing import Dict, Any, Optional

class EventClassifier:
    """
    Classifies macroeconomic events based on surprise and economic context.
    """

    @staticmethod
    def classify_surprise(event_name: str, actual: float, forecast: float) -> str:
        """
        Classifies surprise as 'positive', 'negative', or 'neutral'.
        Handles directionality (e.g., higher unemployment is negative for the economy).
        """
        if actual == forecast:
            return "neutral"
        
        # Events where Higher = Better
        positive_higher = ["GDP", "NFP", "Retail Sales", "ISM Manufacturing PMI", "CPI", "Core CPI"]
        # Events where Higher = Worse (typically)
        negative_higher = ["Unemployment Rate", "Initial Jobless Claims"]
        
        is_positive_higher = any(ext in event_name for ext in positive_higher)
        is_negative_higher = any(ext in event_name for ext in negative_higher)
        
        if is_positive_higher:
            return "positive" if actual > forecast else "negative"
        elif is_negative_higher:
            return "negative" if actual > forecast else "positive"
        
        return "positive" if actual > forecast else "negative"

    @staticmethod
    def classify_monetary_policy(rate_decision: float, consensus: float, statement_tone: str) -> Dict[str, Any]:
        """
        Classifies FOMC/Monetary policy events.
        """
        classification = {
            "surprise": "neutral",
            "tone": statement_tone,  # 'hawkish', 'dovish', 'neutral'
            "stance": "neutral"
        }
        
        if rate_decision > consensus:
            classification["surprise"] = "hawkish_surprise"
        elif rate_decision < consensus:
            classification["surprise"] = "dovish_surprise"
            
        return classification
