import lexiconData from '../data/lexicon.bn.json';
import modelWords from '../data/modelWords.bn.json';
import { EmotionType, LexiconEntry } from '../engine/types';
import { WordThreat } from './types';

export const LEXICON = lexiconData as LexiconEntry[];

/**
 * Every word the backend lip model can output (503 words plus spelling variants), with
 * its English meaning. Copied from Threat_bac/Avail/models/lexicon.json.
 */
const MODEL_WORDS = modelWords as Record<string, string>;

export const EMOTION_LABELS: Record<EmotionType, string> = {
  angry: 'Anger',
  disgust: 'Disgust',
  fear: 'Fear',
  happy: 'Happiness',
  neutral: 'Neutral',
  sad: 'Sadness',
  surprise: 'Surprise',
};

export function lookupWord(word: string): {
  romanized: string | null;
  translation: string | null;
  threat: WordThreat;
} {
  const clean = word.trim();
  const entry = LEXICON.find((item) => item.word === clean);
  const weight = entry?.weight ?? 0;

  return {
    romanized: entry?.romanized ?? null,
    translation: MODEL_WORDS[clean] ?? null,
    threat: weight >= 0.7 ? 'High' : weight >= 0.4 ? 'Medium' : 'Low',
  };
}

export function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
