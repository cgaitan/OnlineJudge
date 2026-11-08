import json
import os
from utils.api import CSRFExemptAPIView, JSONParser

class TranslationAPIView(CSRFExemptAPIView):
    """
    API endpoint for serving translations to the frontend.
    Allows frontend to load translations for different languages.
    """
    
    def get(self, request):
        language = request.GET.get('lang', 'es_ES')
        lang_code = language.split('_')[0] if '_' in language else language
        
        try:
            with open(os.path.join(os.path.dirname(__file__), '../../translations.json'), 'r', encoding='utf-8') as f:
                translations = json.load(f)
            
            # Get the requested language or fallback to default (es_ES for Spanish)
            if lang_code == 'en':
                translation_data = translations.get('en_US', {})
            elif lang_code in ['es', 'es_ES']:
                translation_data = translations.get('es_ES', {})
            else:
                # Default to English if language not found
                translation_data = translations.get('en_US', {})
            
            return self.success(translation_data)
        
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self.error(err="translation-error", msg=f"Error loading translations: {str(e)}")


def get_translation_string(key, language='es_ES'):
    """
    Utility function to get translation string.
    Usage: use_i18n('key') in views or templates
    
    Args:
        key: Translation key (e.g., 'nav_home')
        language: Language code (default: 'es_ES')
    
    Returns:
        Translation string or original key if not found
    """
    translations_file = os.path.join(os.path.dirname(__file__), '../translations.json')
    lang_code = language.split('_')[0] if '_' in language else language
    
    try:
        with open(translations_file, 'r', encoding='utf-8') as f:
            translations = json.load(f)
        
        if lang_code == 'en':
            return translations.get('en_US', {}).get(key, key)
        elif lang_code in ['es', 'es_ES']:
            return translations.get('es_ES', {}).get(key, key)
        else:
            # Default to English
            return translations.get('en_US', {}).get(key, key)
    except Exception as e:
        return key
