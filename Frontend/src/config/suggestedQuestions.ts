export type SuggestedQuestionCategory =
  | "Filtrar"
  | "Comparar"
  | "Ver evolucion"
  | "Promedios"
  | "Cruzar senales";

export type SuggestedQuestion = {
  category: SuggestedQuestionCategory;
  question: string;
};

export const SUGGESTED_QUESTIONS: SuggestedQuestion[] = [
  {
    category: "Filtrar",
    question: "Cuales son las 5 zonas con mayor % Lead Penetration esta semana?",
  },
  {
    category: "Comparar",
    question: "Compara el Perfect Orders entre zonas Wealthy y Non Wealthy en Mexico",
  },
  {
    category: "Ver evolucion",
    question: "Muestra la evolucion de Gross Profit UE en Chapinero ultimas 8 semanas",
  },
  {
    category: "Promedios",
    question: "Cual es el promedio de Lead Penetration por pais?",
  },
  {
    category: "Cruzar senales",
    question: "Que zonas tienen alto Lead Penetration pero bajo Perfect Orders?",
  },
];
