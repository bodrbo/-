function openHullDefect(id) {
  var details = document.getElementById('hull-defect-' + id);
  if (!details) return;
  details.open = true;
  details.scrollIntoView({behavior: 'smooth', block: 'center'});
  details.querySelector('summary').focus({preventScroll: true});
}
document.querySelectorAll('.hull-defect-upload').forEach(function(form) {
  form.addEventListener('submit', async function(event) {
    event.preventDefault();
    var button = form.querySelector('button');
    var status = form.querySelector('[role="status"]');
    button.disabled = true;
    status.textContent = 'Загрузка…';
    try {
      var response = await fetch(form.action, {method: 'POST', body: new FormData(form)});
      var data = await response.json();
      if (!response.ok || data.error) throw new Error(data.error || 'Не удалось загрузить фотографии.');
      window.location.hash = form.closest('details').id;
      window.location.reload();
    } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; }
  });
});
if (window.location.hash.startsWith('#hull-defect-')) {
  var selected = document.getElementById(window.location.hash.slice(1));
  if (selected) selected.open = true;
}
