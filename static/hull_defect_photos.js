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

(function() {
  var modal = document.getElementById('photo-modal');
  if (!modal) return;
  var image = document.getElementById('photo-modal-img');
  var photos = [], index = 0, scrollStyles = null, returnFocus = null;
function positionPhotoCloseButton() {
  var modal = document.getElementById('photo-modal');
  var image = document.getElementById('photo-modal-img');
  if (modal.classList.contains('hidden') || !image.naturalWidth || !image.naturalHeight) return;
  var frame = modal.querySelector('.photo-modal-inner');
  var style = getComputedStyle(modal);
  var availableWidth = modal.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  var availableHeight = modal.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
  var mobile = window.matchMedia('(max-width: 560px)').matches;
  var panelWidth = mobile ? 0 : Math.min(320, availableWidth * 0.35);
  var scale = Math.min((availableWidth - panelWidth) / image.naturalWidth,
                       (mobile ? availableHeight * 0.60 : availableHeight) / image.naturalHeight, 1);
  var width = image.naturalWidth * scale;
  var height = image.naturalHeight * scale;
  frame.style.width = (mobile ? Math.max(width, Math.min(availableWidth, 320)) : width + panelWidth) + 'px';
  frame.style.height = (mobile ? availableHeight : height) + 'px';
  frame.style.setProperty('--photo-width', width + 'px');
  frame.style.setProperty('--photo-height', height + 'px');
  frame.style.setProperty('--photo-panel-width', panelWidth + 'px');
  var close = modal.querySelector('.photo-modal-close');
  close.style.left = (frame.clientWidth + 4) + 'px';
  close.style.top = (-close.offsetHeight - 4) + 'px';
}

  function render() {
    var photo = photos[index];
    image.src = photo.href;
    image.alt = photo.querySelector('img').alt;
    document.getElementById('photo-modal-comment').textContent = photo.closest('.hull-defect-gallery').dataset.photoDescription;
    document.getElementById('photo-modal-comment').classList.remove('hidden');
    var multiple = photos.length > 1;
    modal.querySelectorAll('.photo-modal-nav').forEach(function(button) {button.classList.toggle('hidden', !multiple);});
    var counter = document.getElementById('photo-modal-counter');
    counter.textContent = (index + 1) + ' / ' + photos.length;
    counter.classList.toggle('hidden', !multiple);
    requestAnimationFrame(positionPhotoCloseButton);
  }
  function close() {
    modal.classList.add('hidden');
    image.removeAttribute('src');
    photos = [];
    if (scrollStyles) {
      document.documentElement.style.overflow = scrollStyles[0];
      document.body.style.overflow = scrollStyles[1];
      scrollStyles = null;
    }
    if (returnFocus) returnFocus.focus({preventScroll: true});
  }
  function step(delta) {
    if (!photos.length) return;
    index = (index + delta + photos.length) % photos.length;
    render();
  }
  document.querySelectorAll('.hull-defect-photo-link').forEach(function(link) {
    link.addEventListener('click', function(event) {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      returnFocus = link;
      photos = Array.from(link.closest('.hull-defect-gallery').querySelectorAll('.hull-defect-photo-link'));
      index = photos.indexOf(link);
      if (modal.parentElement !== document.body) document.body.appendChild(modal);
      scrollStyles = [document.documentElement.style.overflow, document.body.style.overflow];
      document.documentElement.style.overflow = 'hidden';
      document.body.style.overflow = 'hidden';
      modal.classList.remove('hidden');
      render();
      modal.querySelector('[data-hull-photo-close]').focus();
    });
  });
  modal.querySelector('[data-hull-photo-close]').addEventListener('click', close);
  modal.querySelector('[data-hull-photo-prev]').addEventListener('click', function(){step(-1);});
  modal.querySelector('[data-hull-photo-next]').addEventListener('click', function(){step(1);});
  modal.addEventListener('click', function(event){if (event.target === modal) close();});
  document.addEventListener('keydown', function(event) {
    if (modal.classList.contains('hidden')) return;
    if (event.key === 'Escape') { event.preventDefault(); close(); }
    if (event.key === 'ArrowLeft') { event.preventDefault(); step(-1); }
    if (event.key === 'ArrowRight') { event.preventDefault(); step(1); }
    if (event.key === 'Tab') {
      var buttons = Array.from(modal.querySelectorAll('button')).filter(function(button){return !button.classList.contains('hidden');});
      var first = buttons[0], last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) {event.preventDefault();last.focus();}
      else if (!event.shiftKey && document.activeElement === last) {event.preventDefault();first.focus();}
    }
  });
  image.addEventListener('load', positionPhotoCloseButton);
  window.addEventListener('resize', positionPhotoCloseButton);
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(positionPhotoCloseButton).observe(modal);
})();
