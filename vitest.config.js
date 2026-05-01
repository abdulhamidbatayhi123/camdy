const { defineConfig } = require('vitest/config');

module.exports = defineConfig({
  test: {
    environment: 'jsdom',
    include: ['web/**/*.test.js'],
    clearMocks: true,
    restoreMocks: true,
  },
});
