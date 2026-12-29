/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        bg: '#090C10',
        card: '#11161F',
        panel: '#0D1219',
        line: 'rgba(255,255,255,0.06)',
        lineStrong: 'rgba(255,255,255,0.12)',
        txt: '#E6EDF3',
        mut: '#8B98A9',
        dim: '#5B6676',
        ok: '#10B981',
        bad: '#EF4444',
        warn: '#F59E0B',
        acc: '#3B82F6',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'Segoe UI', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      keyframes: {
        'dot-pulse': {
          '0%, 100%': { opacity: '1', transform: 'scale(1)' },
          '50%': { opacity: '0.45', transform: 'scale(0.82)' },
        },
        'flash-up': {
          '0%': { backgroundColor: 'rgba(16,185,129,0.28)' },
          '100%': { backgroundColor: 'transparent' },
        },
        'flash-down': {
          '0%': { backgroundColor: 'rgba(239,68,68,0.28)' },
          '100%': { backgroundColor: 'transparent' },
        },
        'view-in': {
          '0%': { opacity: '0', transform: 'translateY(4px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
        'banner-in': {
          '0%': { opacity: '0', transform: 'translateY(-6px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
        'bar-stripe': {
          '0%': { backgroundPosition: '0 0' },
          '100%': { backgroundPosition: '24px 0' },
        },
      },
      animation: {
        'dot-pulse': 'dot-pulse 1.8s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'flash-up': 'flash-up 600ms ease-out',
        'flash-down': 'flash-down 600ms ease-out',
        'view-in': 'view-in 180ms ease-out',
        'banner-in': 'banner-in 180ms ease-out',
        'bar-stripe': 'bar-stripe 1s linear infinite',
      },
    },
  },
  plugins: [],
}
