"""
Sentiment Analysis Service

This module provides sentiment analysis functionality using VADER and TextBlob.
It supports both individual analyzer modes and a hybrid approach for improved accuracy.

Features:
- VADER sentiment analysis (optimized for social media text)
- TextBlob sentiment analysis (better for complex sentences)
- Hybrid approach combining both analyzers
- Detailed analysis with confidence scores and insights
- Comprehensive error handling and fallbacks

Author: AI Assistant
Date: November 2025
"""

import nltk
from nltk.sentiment import SentimentIntensityAnalyzer
from textblob import TextBlob
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SentimentAnalysisService:
    """
    A comprehensive sentiment analysis service that combines VADER and TextBlob
    for improved accuracy and detailed insights.
    """
    
    def __init__(self):
        """Initialize the sentiment analysis service with required dependencies."""
        self._initialize_nltk()
        self._initialize_textblob()
        self.sia = SentimentIntensityAnalyzer()
        # Load a small domain-tuned lexicon and enable our enhanced scoring helpers
        self._load_custom_lexicon()
        logger.info("SentimentAnalysisService initialized successfully")
    
    def _initialize_nltk(self):
        """Download and initialize NLTK VADER lexicon if needed."""
        try:
            nltk.data.find('sentiment/vader_lexicon.zip')
            logger.info("VADER lexicon already available")
        except LookupError:
            logger.info("Downloading VADER lexicon...")
            nltk.download('vader_lexicon', quiet=True)
            logger.info("VADER lexicon downloaded successfully")
    
    def _initialize_textblob(self):
        """Initialize TextBlob (downloads corpora on first use if needed)."""
        try:
            # TextBlob will automatically download required corpora on first use
            test_blob = TextBlob("test")
            _ = test_blob.sentiment  # Trigger any needed downloads
            logger.info("TextBlob initialized successfully")
        except Exception as e:
            logger.warning(f"TextBlob initialization warning: {e}")
            # TextBlob will still work, just might download on first real use

    def _load_custom_lexicon(self):
        """Add a small custom lexicon tuned for reviews and common slang/emojis.
        This is intentionally small and conservative; expand as you collect domain data.
        """
        try:
            CUSTOM_LEXICON = {
                "rip-off": -3.0, "money pit": -3.0, "nickel-and-dime": -2.5,
                "works like a charm": 3.0, "rock solid": 2.5, "top-notch": 2.8,
                "meh": -0.8, "mid": -0.7, "chef's kiss": 2.5, "goated": 2.2,
                "laggy": -2.0, "buggy": -2.2, "paywall": -1.8,
                "scammy": -2.6, "refund": -0.7, "refunded": 0.5,
                "🔥": 2.2, "🤮": -2.5, "🙃": -1.2, "💀": -1.5, "😂": 0.8,
                "smh": -1.2, "lmao": 0.7, "lol": 0.5, "ugh": -1.6
            }
            self.sia.lexicon.update(CUSTOM_LEXICON)
            logger.info("Custom VADER lexicon loaded (sample entries)")
        except Exception as e:
            logger.warning(f"Failed to load custom lexicon: {e}")

    def _clause_aware_compound(self, text, rhs_weight=1.6, lhs_weight=1.0):
        """Compute a clause-aware compound score: give more weight to clauses after contrastive markers."""
        import re
        CONTRAST = re.compile(r"\b(but|however|though|yet|although|except)\b", re.I)
        parts = CONTRAST.split(text, maxsplit=1)
        if len(parts) >= 3:
            lhs, marker, rhs = parts[0], parts[1], parts[2]
            lhs_score = self.sia.polarity_scores(lhs).get("compound", 0.0)
            rhs_score = self.sia.polarity_scores(rhs).get("compound", 0.0)
            compound = (lhs_weight * lhs_score + rhs_weight * rhs_score) / (lhs_weight + rhs_weight)
        else:
            compound = self.sia.polarity_scores(text).get('compound', 0.0)
        return compound

    def _detect_sarcasm(self, text):
        """High-precision sarcasm cues (not exhaustive). Return True if likely sarcastic."""
        import re
        SARCASM_PATTERNS = [
            r'\byeah right\b', r'\bas if\b', r'"(great|amazing|helpful|best)"',
            r'\b(just great|love that for me)\b', r'\bwhat a time\b', r'/s\b', r'#sarcasm\b',
            r'\b(great|amazing|awesome)\b.*(broke|crash|lag|refund|bug|late|useless)',
            r'🙃|🤡|🙄'
        ]
        SARCASM_RE = re.compile('|'.join(SARCASM_PATTERNS), re.I)
        return bool(SARCASM_RE.search(text))

    def _sarcasm_adjust(self, score, text, flip_strength=0.6, dampen=0.35):
        """Adjust score if sarcasm detected: soften or flip mild positive scores."""
        if self._detect_sarcasm(text):
            if score > 0.2:
                return max(-1.0, score * (-flip_strength))  # soft flip
            else:
                return min(-1.0, score * (1 + dampen))      # a bit more negative
        return score

    def _vader_plus(self, text):
        """Enhanced VADER score that includes clause-awareness, punctuation, elongated tokens, and sarcasm heuristics."""
        import re, string
        text_str = str(text)

        # 1) clause-aware base
        score = self._clause_aware_compound(text_str)

        # 2) exclamation emphasis (bounded)
        exclam = text_str.count('!')
        score += min(0.15, 0.03 * exclam) if score > 0 else -min(0.15, 0.03 * exclam)

        # 3) elongated words & ALL-CAPS emphasis
        elongated = re.findall(r'(.)\1{2,}', text_str)
        caps_tokens = [t for t in text_str.split() if t.isupper() and len(t) > 2 and t.strip(string.punctuation)]
        boost = 0.05 * len(elongated) + 0.04 * len(caps_tokens)
        score += boost if score > 0 else -boost

        # 4) sarcasm adjustment
        score = self._sarcasm_adjust(score, text_str)

        # Keep bounded
        score = max(-1.0, min(1.0, score))

        # Also return raw VADER breakdown for compatibility
        vader_scores = self.sia.polarity_scores(text_str)
        return round(score, 4), vader_scores

    def _determine_label_and_emoji(self, compound, vader_scores, neutral_threshold=0.6):
        """Decide the label with an override when neutral proportion dominates.
        Rationale: when neutral is dominant and compound is near-zero we prefer Neutral label.
        """
        neutral_override = False
        if vader_scores.get('neu', 0) >= neutral_threshold and vader_scores.get('neu', 0) > vader_scores.get('pos', 0) and abs(compound) < 0.35:
            neutral_override = True
            sentiment_label = "Neutral"
            emoji = "😐"
        else:
            if compound >= 0.05:
                sentiment_label = "Positive"
                emoji = "😊"
            elif compound <= -0.05:
                sentiment_label = "Negative"
                emoji = "😡"
            else:
                sentiment_label = "Neutral"
                emoji = "😐"
        return sentiment_label, emoji, neutral_override
    
    def analyze_sentiment(self, text, show_details=False, use_hybrid=True):
        """
        Analyze sentiment using VADER with enhanced details
        
        Args:
            text (str): Text to analyze
            show_details (bool): Include additional analysis details
            use_hybrid (bool): Use hybrid VADER + TextBlob approach for better accuracy
        
        Returns:
            dict: Sentiment analysis results including label, emoji, scores, and compound score
        
        Note:
            VADER works best with simple, direct sentiment expressions.
            Complex negations or idiomatic expressions may not be accurately classified.
            Hybrid mode combines VADER and TextBlob for improved accuracy.
        """
        try:
            if use_hybrid:
                return self.analyze_sentiment_hybrid(text, show_details)
            
            # Original VADER-only analysis
            # Use enhanced VADER++ scoring
            vader_plus_score, sentiment_scores = self._vader_plus(text)
            compound_score = vader_plus_score

            # Determine label with neutral-dominance override
            sentiment_label, emoji, neutral_override = self._determine_label_and_emoji(compound_score, sentiment_scores)

            result = {
                'label': sentiment_label,
                'emoji': emoji,
                'scores': sentiment_scores,
                'compound': compound_score,
                'analyzer': 'VADER',
                'vader_plus': round(vader_plus_score, 4),
                'neutral_override': neutral_override
            }

            # Add additional details if requested
            if show_details:
                result['details'] = {
                    'text_length': len(text),
                    'word_count': len(text.split()),
                    'confidence': round(abs(compound_score), 4),
                    'is_neutral_heavy': sentiment_scores['neu'] > 0.6,
                    'vader_breakdown': {
                        'positive': round(sentiment_scores['pos'], 4),
                        'negative': round(sentiment_scores['neg'], 4),
                        'neutral': round(sentiment_scores['neu'], 4)
                    }
                }
            
            return result
            
        except Exception as e:
            logger.error(f"Error in analyze_sentiment: {e}")
            return self._get_fallback_result(text, str(e))
    
    def analyze_sentiment_hybrid(self, text, show_details=False):
        """
        Hybrid sentiment analysis combining VADER and TextBlob
        
        This approach combines the strengths of both analyzers:
        - VADER: Excellent for social media, emojis, and informal text
        - TextBlob: Better at handling complex sentences and context
        
        Args:
            text (str): Text to analyze
            show_details (bool): Include additional analysis details
        
        Returns:
            dict: Enhanced sentiment analysis results with hybrid scoring
        """
        try:
            text_str = str(text)
            
            # Use enhanced VADER++ score
            vader_plus_score, vader_scores = self._vader_plus(text_str)
            vader_compound = vader_plus_score

            # TextBlob analysis
            try:
                blob = TextBlob(text_str)
                textblob_polarity = blob.sentiment.polarity
                textblob_subjectivity = blob.sentiment.subjectivity
            except Exception as e:
                logger.warning(f"TextBlob analysis failed, using VADER fallback: {e}")
                # Fallback to VADER only if TextBlob fails
                textblob_polarity = vader_compound
                textblob_subjectivity = 0.5

            # Weighted combination (VADER 60%, TextBlob 40%) using enhanced VADER++ score
            combined_score = (vader_compound * 0.6) + (textblob_polarity * 0.4)

            # Check if both analyzers agree (within 0.3 threshold)
            agreement = abs(vader_compound - textblob_polarity) < 0.3

            # Determine sentiment label with neutral-dominance override
            sentiment_label, emoji, neutral_override = self._determine_label_and_emoji(combined_score, vader_scores)

            # Calculate enhanced confidence
            base_confidence = abs(combined_score)
            agreement_boost = 0.15 if agreement else 0
            confidence = min(base_confidence + agreement_boost, 1.0)

            # If neutral override happened, reduce confidence a bit (ambiguous)
            if neutral_override:
                confidence = min(confidence, 0.6)

            result = {
                'label': sentiment_label,
                'emoji': emoji,
                'combined_score': round(combined_score, 4),
                'confidence': round(confidence, 4),
                'analyzer': 'Hybrid (VADER + TextBlob)',
                'vader_score': round(vader_compound, 4),
                'textblob_score': round(textblob_polarity, 4),
                'models_agree': agreement,
                'neutral_override': neutral_override,
                'scores': vader_scores  # Keep VADER detailed scores for compatibility
            }
            
            # Add additional details if requested
            if show_details:
                result['details'] = {
                    'text_length': len(text_str),
                    'word_count': len(text_str.split()),
                    'confidence': round(confidence, 4),
                    'is_neutral_heavy': vader_scores['neu'] > 0.8,
                    'subjectivity': round(textblob_subjectivity, 4),
                    'vader_breakdown': {
                        'positive': round(vader_scores['pos'], 4),
                        'negative': round(vader_scores['neg'], 4),
                        'neutral': round(vader_scores['neu'], 4)
                    },
                    'agreement_details': {
                        'models_agree': agreement,
                        'score_difference': round(abs(vader_compound - textblob_polarity), 4),
                        'note': 'Both models agree on sentiment' if agreement else 'Models show different sentiment strengths'
                    }
                }
            
            return result
            
        except Exception as e:
            logger.error(f"Error in analyze_sentiment_hybrid: {e}")
            return self._get_fallback_result(text, str(e))
    
    def compare_analyzers(self, text, show_details=True):
        """
        Compare VADER-only vs Hybrid analysis side-by-side
        
        Args:
            text (str): Text to analyze
            show_details (bool): Include detailed breakdown
        
        Returns:
            dict: Comparison results with both analyses and metrics
        """
        try:
            # Get both analyses
            vader_only = self.analyze_sentiment(text, show_details=show_details, use_hybrid=False)
            hybrid = self.analyze_sentiment(text, show_details=show_details, use_hybrid=True)
            
            # Compare results
            same_label = vader_only['label'] == hybrid['label']
            
            comparison = {
                'text': text,
                'vader_only': vader_only,
                'hybrid': hybrid,
                'comparison': {
                    'same_label': same_label,
                    'vader_confidence': vader_only.get('confidence', abs(vader_only.get('compound', 0))),
                    'hybrid_confidence': hybrid['confidence'],
                    'confidence_improvement': round(
                        hybrid['confidence'] - vader_only.get('confidence', abs(vader_only.get('compound', 0))), 
                        4
                    ),
                    'recommendation': 'Hybrid' if hybrid['confidence'] > vader_only.get('confidence', abs(vader_only.get('compound', 0))) else 'VADER'
                }
            }
            
            return comparison
            
        except Exception as e:
            logger.error(f"Error in compare_analyzers: {e}")
            return {'error': str(e), 'text': text}
    
    def generate_insights(self, sentiment_result):
        """
        Generate insights based on sentiment analysis results
        
        Args:
            sentiment_result (dict): Results from sentiment analysis
        
        Returns:
            list: List of insight strings
        """
        insights = []
        
        try:
            details = sentiment_result.get('details', {})
            
            if details.get('is_neutral_heavy'):
                insights.append("⚠️ High neutral content detected. The text may contain complex language or mixed sentiments.")
            
            confidence = details.get('confidence', sentiment_result.get('confidence', 0))
            if confidence < 0.1:
                insights.append("⚠️ Low confidence score. The sentiment is very close to neutral.")
            elif confidence > 0.7:
                insights.append("✓ High confidence score. The sentiment is very clear.")
            
            if details.get('word_count', 0) < 5:
                insights.append("ℹ️ Short text. Longer texts may provide more accurate analysis.")
            
            # Hybrid-specific insights
            if sentiment_result.get('analyzer') == 'Hybrid (VADER + TextBlob)':
                if sentiment_result.get('models_agree'):
                    insights.append("✓ Both VADER and TextBlob agree on the sentiment.")
                else:
                    insights.append("⚠️ VADER and TextBlob show different sentiment strengths.")
                
                subjectivity = details.get('subjectivity', 0)
                if subjectivity > 0.7:
                    insights.append("ℹ️ Highly subjective text detected (opinions, emotions).")
                elif subjectivity < 0.3:
                    insights.append("ℹ️ Objective text detected (facts, neutral statements).")
            
        except Exception as e:
            logger.error(f"Error generating insights: {e}")
            insights.append("⚠️ Unable to generate detailed insights.")
        
        return insights
    
    def _get_fallback_result(self, text, error_msg):
        """
        Generate a fallback result when analysis fails
        
        Args:
            text (str): Original text
            error_msg (str): Error message
        
        Returns:
            dict: Fallback sentiment result
        """
        return {
            'label': 'Neutral',
            'emoji': '😐',
            'scores': {'pos': 0.0, 'neu': 1.0, 'neg': 0.0, 'compound': 0.0},
            'compound': 0.0,
            'analyzer': 'Fallback',
            'error': error_msg,
            'confidence': 0.0
        }
    
    def get_test_samples(self):
        """
        Get predefined test samples for sentiment analysis validation
        
        Returns:
            list: List of test samples with expected results
        """
        return [
            {
                'id': 1,
                'text': "This movie doesn't scrape the bottom of the barrel. This movie isn't the bottom of the barrel. This movie isn't below the bottom of the barrel. This movie doesn't deserve to be mentioned in the same sentence with barrels.",
                'expected': 'Negative',
                'note': 'Complex negations - VADER may struggle with this'
            },
            {
                'id': 2,
                'text': "This movie is terrible, awful, and horrible. I hated every minute of it.",
                'expected': 'Negative',
                'note': 'Simple negative words - VADER handles this well'
            },
            {
                'id': 3,
                'text': "This movie is amazing! Best film I've ever seen. Absolutely loved it!",
                'expected': 'Positive',
                'note': 'Simple positive words - VADER handles this well'
            },
            {
                'id': 4,
                'text': "The movie was okay. Nothing special but not bad either.",
                'expected': 'Neutral',
                'note': 'Mixed sentiment - may lean positive'
            },
            {
                'id': 5,
                'text': "Worst movie ever! Complete waste of time and money.",
                'expected': 'Negative',
                'note': 'Clear negative sentiment'
            },
            {
                'id': 6,
                'text': "I absolutely hated this film. Boring, terrible acting, awful plot.",
                'expected': 'Negative',
                'note': 'Strong negative sentiment'
            }
        ]
    
    def test_samples_analysis(self):
        """
        Run analysis on test samples and return results with accuracy metrics
        
        Returns:
            dict: Test results with accuracy statistics
        """
        test_reviews = self.get_test_samples()
        results = []
        
        for review in test_reviews:
            sentiment = self.analyze_sentiment(review['text'], show_details=True)
            results.append({
                'id': review['id'],
                'text': review['text'],
                'expected': review['expected'],
                'actual': sentiment['label'],
                'correct': sentiment['label'] == review['expected'],
                'sentiment': sentiment,
                'note': review['note']
            })
        
        # Calculate accuracy
        correct_count = sum(1 for r in results if r['correct'])
        accuracy = (correct_count / len(results)) * 100
        
        return {
            'results': results,
            'summary': {
                'total': len(results),
                'correct': correct_count,
                'accuracy': f"{accuracy:.1f}%"
            },
            'info': {
                'analyzer': 'Hybrid (VADER + TextBlob)',
                'description': 'Combines VADER (60%) and TextBlob (40%) for improved accuracy',
                'best_for': 'Social media text, reviews, and complex sentences',
                'improvements': 'Better handling of context and complex language patterns'
            }
        }


# Create a singleton instance for easy importing
sentiment_service = SentimentAnalysisService()

# Convenience functions for backward compatibility
def analyze_sentiment(text, show_details=False, use_hybrid=True):
    """Convenience function that uses the singleton service instance"""
    return sentiment_service.analyze_sentiment(text, show_details, use_hybrid)

def analyze_sentiment_hybrid(text, show_details=False):
    """Convenience function that uses the singleton service instance"""
    return sentiment_service.analyze_sentiment_hybrid(text, show_details)
