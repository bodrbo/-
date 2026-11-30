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
      window.location.hash = 'hull-defect-' + form.dataset.defectId;
      window.location.reload();
    } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; }
  });
});
(function() {
  var modal = document.getElementById('photo-modal');
  if (!modal) return;
  var image = document.getElementById('photo-modal-img');
  var photos = [], index = 0, scrollStyles = null, returnFocus = null, currentDefect = null;
  var controls = document.getElementById('hull-photo-controls');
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
    image.src = photo ? photo.href : 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400"><rect width="100%" height="100%" fill="#edf1f3"/><text x="50%" y="50%" text-anchor="middle" font-family="sans-serif" font-size="22" fill="#53626b">Фотографий пока нет</text></svg>');
    image.alt = photo ? photo.dataset.alt : 'Фотографий пока нет';
    document.getElementById('photo-modal-comment').textContent = currentDefect.dataset.photoDescription;
    controls.querySelectorAll('[data-photo-delete-index]').forEach(function(form){form.hidden = Number(form.dataset.photoDeleteIndex) !== index;});
    document.getElementById('photo-modal-comment').classList.remove('hidden');
    var multiple = photos.length > 1;
    modal.querySelectorAll('.photo-modal-nav').forEach(function(button) {button.classList.toggle('hidden', !multiple);});
    var counter = document.getElementById('photo-modal-counter');
    counter.textContent = (index + 1) + ' / ' + photos.length;
    counter.classList.toggle('hidden', !multiple);
    modal.querySelector('.work-photo-details').scrollTop = 0;
    requestAnimationFrame(positionPhotoCloseButton);
  }
  function close() {
    modal.classList.add('hidden');
    if (currentDefect && controls.firstElementChild) currentDefect.appendChild(controls.firstElementChild);
    currentDefect = null;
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
  window.openHullDefect = function(id) {
    var source = document.getElementById('hull-defect-' + id);
    if (!source) return;
    if (currentDefect) close();
    returnFocus = document.activeElement;
    currentDefect = source;
    photos = Array.from(source.querySelectorAll('[data-hull-photo]'));
    index = 0;
    var tools = source.querySelector('.hull-defect-tools');
    if (tools) controls.appendChild(tools);
    if (modal.parentElement !== document.body) document.body.appendChild(modal);
    scrollStyles = [document.documentElement.style.overflow, document.body.style.overflow];
    document.documentElement.style.overflow = 'hidden';
    document.body.style.overflow = 'hidden';
    modal.classList.remove('hidden');
    render();
    modal.querySelector('[data-hull-photo-close]').focus();
  };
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
      var buttons = Array.from(modal.querySelectorAll('button, input, [href]')).filter(function(button){return button.getClientRects().length && !button.disabled;});
      var first = buttons[0], last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) {event.preventDefault();last.focus();}
      else if (!event.shiftKey && document.activeElement === last) {event.preventDefault();first.focus();}
    }
  });
  if (window.location.hash.startsWith('#hull-defect-')) {
    var id = window.location.hash.slice('#hull-defect-'.length);
    if (/^\d+$/.test(id)) window.openHullDefect(id);
  }
  image.addEventListener('load', positionPhotoCloseButton);
  window.addEventListener('resize', positionPhotoCloseButton);
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(positionPhotoCloseButton).observe(modal);
})();
