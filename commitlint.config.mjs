// Subjects may start with a product name (README, NestJS, FastAPI), so subject case is not enforced.
export default {
  extends: ['@commitlint/config-conventional'],
  rules: { 'body-max-line-length': [0], 'subject-case': [0] },
};
