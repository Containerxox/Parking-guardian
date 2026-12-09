import js from "@eslint/js";
import globals from "globals";
import react from "eslint-plugin-react";
import reactHooks from "eslint-plugin-react-hooks";

export default [
  { ignores: ["dist/"] },
  js.configs.recommended,
  {
    files: ["**/*.{js,jsx}"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: globals.browser,
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    plugins: { react, "react-hooks": reactHooks },
    settings: { react: { version: "detect" } },
    rules: {
      // JSX에서 쓴 컴포넌트를 "사용함"으로 인식시킨다(없으면 no-unused-vars 가 오탐한다).
      "react/jsx-uses-vars": "error",
      // 코드가 `import React`를 그대로 쓰므로 "사용함"으로 인식시킨다.
      "react/jsx-uses-react": "error",
      "react/jsx-no-undef": "error",
      "react/jsx-key": "warn",
      // CRA(react-app 프리셋)와 같은 기준: 함수 인자와 catch 변수는 검사하지 않고 경고로만 둔다.
      "no-unused-vars": ["warn", { args: "none", ignoreRestSiblings: true, caughtErrors: "none" }],
      // Hooks 규칙은 CRA(react-app 프리셋)에서 쓰던 것과 같은 두 개만 켠다.
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "warn",
    },
  },
  {
    // Vite 설정 파일은 Node 에서 실행된다.
    files: ["vite.config.js", "eslint.config.js"],
    languageOptions: { globals: globals.node },
  },
];
