import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 개발 서버(npm run dev)만의 설정이다. 운영 이미지는 빌드 결과(dist)를 nginx가 서빙한다.
export default defineConfig({
  plugins: [react()],
  server: {
    // 백엔드 CORS_ORIGINS 기본값(http://localhost:3000)과 같은 포트를 쓴다.
    port: 3000,
    strictPort: true,
    // 화면의 API 주소가 상대경로(/api/v1)이므로 개발 서버가 백엔드로 넘겨 준다. 운영의 nginx /api/ 와 같은 역할이다.
    proxy: {
      "/api": {
        target: process.env.DEV_PROXY_TARGET || "http://localhost:5000",
        // 브라우저가 보낸 Host(localhost:3000)를 유지한다. 백엔드가 만드는 이미지 주소가 개발 서버 주소가 되어야 한다.
        changeOrigin: false,
      },
    },
  },
});
