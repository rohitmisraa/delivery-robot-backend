document.addEventListener("alpine:init", () => {
  Alpine.data("shell", () => ({
    init() {
      const paint = () => {
        const text = new Date().toLocaleTimeString();
        document.querySelectorAll("[data-clock]").forEach((node) => {
          node.textContent = text;
        });
      };
      paint();
      this.timer = setInterval(paint, 1000);
    },
    destroy() {
      clearInterval(this.timer);
    },
  }));
});
