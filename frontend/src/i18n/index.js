import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "../locales/en.json";
import mr from "../locales/mr.json";
import hi from "../locales/hi.json";

const savedLang = (() => {
  try {
    return localStorage.getItem("sr_lang") || "en";
  } catch {
    return "en";
  }
})();

i18n.use(initReactI18next).init({
  resources: {
    en: { translation: en },
    mr: { translation: mr },
    hi: { translation: hi },
  },
  lng: ["en", "mr", "hi"].includes(savedLang) ? savedLang : "en",
  fallbackLng: "en",
  interpolation: {
    escapeValue: false,
  },
});

export const LANGUAGE_OPTIONS = [
  { code: "en", label: "EN" },
  { code: "mr", label: "मरा" },
  { code: "hi", label: "हिं" },
];

export default i18n;
