/** Keys = English text. Adding a language = adding its dictionary (Arabic switches the interface to right-to-left). */
export type Lang = 'en' | 'fr' | 'ar'
const dict: Record<Lang, Record<string, string>> = { en: {}, fr: {}, ar: {} }
const current = { lang: 'en' as Lang }
export const getLang = () => current.lang
export const getDir = () => (current.lang === 'ar' ? 'rtl' : 'ltr')
export const t = (s: string) => dict[current.lang][s] ?? s
