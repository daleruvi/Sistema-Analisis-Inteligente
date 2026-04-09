/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        primary: {
          50: '#fff4f1',
          100: '#ffe6df',
          200: '#ffcbbd',
          300: '#ffa892',
          400: '#ff7a5c',
          500: '#FF441F',
          600: '#e63b1b',
          700: '#c73016',
          800: '#a52813',
          900: '#862111',
        },

        secondary: {
          50: '#fff7f5',
          100: '#ffeceb',
          200: '#ffd5d1',
          300: '#ffb3a8',
          400: '#ff8a75',
          500: '#ff6a52',
          600: '#e65a45',
          700: '#cc4c3a',
          800: '#a83f30',
          900: '#873227',
        },

        gray: {
          50: '#fafafa',
          100: '#f4f4f5',
          200: '#e4e4e7',
          300: '#d4d4d8',
          400: '#a1a1aa',
          500: '#71717a',
          600: '#52525b',
          700: '#3f3f46',
          800: '#27272a',
          900: '#18181b',
          950: '#09090b',
        },
      },

      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
      },

      animation: {
        'fade-in': 'fadeIn 0.5s ease-out',
        'slide-up': 'slideUp 0.4s ease-out',
        'scale-in': 'scaleIn 0.25s ease-out',
        'pulse-primary': 'pulsePrimary 2s infinite',
      },

      keyframes: {
        fadeIn: {
          '0%': { opacity: '0' },
          '100%': { opacity: '1' },
        },
        slideUp: {
          '0%': { transform: 'translateY(20px)', opacity: '0' },
          '100%': { transform: 'translateY(0)', opacity: '1' },
        },
        scaleIn: {
          '0%': { transform: 'scale(0.95)', opacity: '0' },
          '100%': { transform: 'scale(1)', opacity: '1' },
        },
        pulsePrimary: {
          '0%, 100%': { boxShadow: '0 0 0 0 rgba(255, 68, 31, 0.6)' },
          '70%': { boxShadow: '0 0 0 10px rgba(255, 68, 31, 0)' },
        },
      },

      boxShadow: {
        'primary': '0 10px 25px rgba(255, 68, 31, 0.15)',
        'primary-lg': '0 20px 40px rgba(255, 68, 31, 0.2)',
      },
    },
  },
  plugins: [],
}