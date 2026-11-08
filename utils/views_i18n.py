"""
Internationalization (i18n) utilities for OnlineJudge 2.0
Provides translation functions and endpoints for multilingual support.
"""

import json
import os
from django.conf import settings
from utils.api import CSRFExemptAPIView, JSONParser, JSONResponse, ContentType


class TranslationManager:
    """
    Manages translations for the application.
    Provides methods to get translated strings based on language preference.
    """
    
    TRANSLATIONS_FILE = os.path.join(os.path.dirname(__file__), '../api/translations.json')
    
    @classmethod
    def get_language_code(cls, request):
        """
        Get the preferred language code from the request.
        
        Checks:
        1. Language cookie (preferred)
        2. Accept-Language header
        3. Session language preference
        4. Default (en_US)
        """
        # Check cookie first
        lang_cookie = request.COOKIES.get('language') or request.COOKIES.get('lang')
        if lang_cookie:
            return lang_cookie
        
        # Check session
        try:
            user = request.user
            if hasattr(user, 'language'):
                return getattr(user, 'language', None)
        except:
            pass
        
        # Check Accept-Language header (simple parsing)
        accept_language = request.META.get('HTTP_ACCEPT_LANGUAGE', 'en')
        parts = accept_language.split(',')
        for part in parts:
            lang = part.strip().split(';')[0].strip()
            if lang.startswith('es'):
                return lang
            elif lang == 'en':
                return 'en_US'
        
        # Check query parameter (for API requests)
        lang_param = request.GET.get('lang') or request.GET.get('language')
        if lang_param:
            return lang_param
        
        # Default to English
        return 'en_US'
    
    @classmethod
    def get_translations(cls, lang_code='en_US'):
        """
        Load translations for the given language code.
        
        Args:
            lang_code: Language code (e.g., 'en_US', 'es_ES')
        
        Returns:
            dict: Translations dictionary
        """
        if not os.path.exists(cls.TRANSLATIONS_FILE):
            return cls._get_default_translations()
        
        try:
            with open(cls.TRANSLATIONS_FILE, 'r', encoding='utf-8') as f:
                translations = json.load(f)
            
            # Get the requested language or fallback to en_US
            if lang_code == 'en':
                return translations.get('en_US', {})
            elif lang_code.startswith('es'):
                return translations.get('es_ES', {})
            else:
                return translations.get('en_US', {})
        except Exception as e:
            print(f"Error loading translations: {e}")
            return cls._get_default_translations()
    
    @staticmethod
    def _get_default_translations():
        """Return default English translations if file doesn't exist."""
        return {
            "msg_success": "Success",
            "msg_error": "Operation failed",
            "nav_home": "Home",
            "nav_problems": "Problems",
            "nav_contests": "Contests",
            "submit": "Submit",
            "cancel": "Cancel",
            "error": "Error"
        }
    
    @classmethod
    def t(cls, key, lang_code='en_US'):
        """
        Get a translated string.
        
        Args:
            key: Translation key (e.g., 'nav_home')
            lang_code: Language code
        
        Returns:
            str: Translated string or the original key if not found
        """
        translations = cls.get_translations(lang_code)
        return translations.get(key, key)


# Add translation method to JSONResponse for convenient use in API views
class TranslatedJSONResponse(JSONResponse):
    """
    JSONResponse that supports internationalization.
    
    Usage:
        response = TranslatedJSONResponse.response(data)
        response.lang = 'es_ES'  # Set language preference
    """
    
    @classmethod
    def response(cls, data, lang='en_US'):
        resp = super().response(data)
        resp.lang = lang
        return resp


# Translation endpoint view
class TranslationEndpointView(CSRFExemptAPIView):
    """
    API endpoint for serving translations to the frontend.
    
    GET /api/translations/?lang={language_code}
    """
    
    def get(self, request):
        language = request.GET.get('lang', TranslationManager.get_language_code(request))
        
        try:
            translations = TranslationManager.get_translations(language)
            
            return self.success(translations)
        
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self.error(
                err="translation-error", 
                msg=f"Error loading translations: {str(e)}"
            )


def translate_message(msg_key, lang_code='en_US'):
    """
    Utility function to translate message keys.
    
    Usage:
        translated_msg = translate_message('nav_home')
    """
    return TranslationManager.t(msg_key, lang_code)
