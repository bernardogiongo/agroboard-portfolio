function getCsrfToken() {
  const m = document.cookie.match(/(?:^|; )csrf-token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : '';
}
window.csrfFetch = function(url, opts = {}) {
  const method = (opts.method || 'GET').toUpperCase();
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    opts.headers = Object.assign(
      { 'X-CSRF-Token': getCsrfToken() },
      opts.headers || {}
    );
  }
  return fetch(url, opts);
};
