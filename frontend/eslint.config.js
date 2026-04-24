import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import { defineConfig, globalIgnores } from 'eslint/config'

export default defineConfig([
  // Ignore build artifacts and dependencies
  globalIgnores(['dist/**', 'node_modules/**', 'public/**']),

  {
    files: ['**/*.{js,jsx}'],
    extends: [
      js.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
      parserOptions: {
        ecmaVersion: 'latest',
        ecmaFeatures: { jsx: true },
        sourceType: 'module',
      },
    },
    rules: {
      // Allow: _ prefix, React components (PascalCase), and ALL_CAPS constants
      'no-unused-vars': ['error', {
        varsIgnorePattern: '^(_|[A-Z])',   // _ prefix OR starts with uppercase (PascalCase + ALL_CAPS)
        argsIgnorePattern: '^_',
        caughtErrorsIgnorePattern: '^_',
      }],

      // ── Console ───────────────────────────────────────────────
      // Allow warn/error (intentional diagnostics), prohibit log/info/debug in prod
      'no-console': ['warn', { allow: ['warn', 'error'] }],

      // ── Code quality ──────────────────────────────────────────
      'no-debugger':  'error',
      'no-alert':     'warn',
      'eqeqeq':       ['warn', 'always', { null: 'ignore' }],
      'no-var':        'error',
      'prefer-const':  'warn',

      // ── Relaxed rules (intentional patterns in codebase) ──────
      'no-empty': ['error', { allowEmptyCatch: true }], // catch{} is valid for fire-and-forget
    },
  },
])

