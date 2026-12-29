import { computed, ref } from 'vue';
import {
    languageStorageKey,
    readStoredLanguage,
    translations,
    type Language,
} from '../i18n';

export function useLanguage(initialLanguage?: Language | null) {
    const language = ref<Language>(initialLanguage ?? readStoredLanguage());
    if (initialLanguage && globalThis.window !== undefined) {
        globalThis.localStorage.setItem(languageStorageKey, initialLanguage);
    }
    const copy = computed(() => translations[language.value]);
    function setLanguage(value: Language) {
        language.value = value;
        globalThis.localStorage.setItem(languageStorageKey, value);
    }
    return { language, copy, setLanguage };
}
