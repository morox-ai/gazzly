export const MAX_INTERESTS = 3000;

const MIN_INTERESTS = 3;

export const interestsProblem = (interests: string): string | undefined =>
  interests.trim().length < MIN_INTERESTS ? 'Напиши хотя бы одну тему.' : undefined;
