function report(event, data) {
  fetch('/report', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({page: document.body.dataset.page, event, data: data || {}})}).catch(() => {});
}
