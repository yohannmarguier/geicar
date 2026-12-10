// Shared Tailwind (Play CDN) theme — mirrors the EcoSense slide deck art direction.
tailwind.config = {
  theme: {
    extend: {
      fontFamily: {
        sans: ['Poppins', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
      colors: {
        mint: '#effceb',     // page background
        sage: '#b8daac',     // light green (borders, soft text on dark)
        leaf: '#9fd08e',     // soft green
        primary: '#4f943c',  // section bars / eyebrows
        deep: '#274e13',     // titles, dark cards, footer line
        pink: '#ff69b4',     // accent (title underline, active tab, arrows)
        blush: '#fde8ef',    // soft pink background
      },
    },
  },
};
