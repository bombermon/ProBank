(function () {
  window.renderAiMarkdown = function (el, markdownText) {
    if (!el) return;
    if (!markdownText) {
      el.innerHTML = "";
      return;
    }
    if (typeof marked === "undefined" || typeof DOMPurify === "undefined") {
      el.textContent = markdownText;
      el.classList.add("ai-markdown");
      return;
    }
    var html = marked.parse(markdownText, { breaks: true, mangle: false, headerIds: false });
    el.innerHTML = DOMPurify.sanitize(html);
    el.classList.add("ai-markdown");
    el.classList.remove("hidden");
  };
})();
