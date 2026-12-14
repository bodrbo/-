(function () {
  'use strict';
  var source = document.getElementById('contract-clause-data');
  var editor = document.getElementById('contract-clause-editor');
  var hidden = document.getElementById('contract-clauses-json');
  if (!source || !editor || !hidden) return;
  var clauses = JSON.parse(source.textContent);
  var photos = JSON.parse(document.getElementById('contract-photo-data').textContent);
  while (photos.length < clauses.length) photos.push([]);
  var pending = false;
  function sync() {
    document.getElementById('contract-photos-json').value = JSON.stringify(photos);
    hidden.value = JSON.stringify(clauses);
    document.getElementById('contract-signatures-number').textContent =
      (clauses.length + 1) + '. Реквизиты и подписи сторон (формируется автоматически)';
    document.getElementById('contract-clause-add').disabled = clauses.length >= 100;
  }
  function button(label, action, disabled) {
    var element = document.createElement('button');
    element.type = 'button'; element.className = 'btn-secondary';
    element.textContent = label; element.disabled = !!disabled;
    element.addEventListener('click', action); return element;
  }
  function render(focusIndex) {
    editor.replaceChildren();
    clauses.forEach(function (text, index) {
      var block = document.createElement('div'); block.className = 'contract-clause-row';
      var label = document.createElement('label'); label.textContent = 'Пункт ' + (index + 1);
      var input = document.createElement('textarea');
      input.id = 'contract-clause-' + index; label.htmlFor = input.id;
      input.value = text; input.rows = 5; input.maxLength = 12000;
      input.addEventListener('input', function () { clauses[index] = input.value; sync(); });
      var actions = document.createElement('div'); actions.className = 'contract-clause-actions';
      actions.appendChild(button('Выше', function () {
        var previous = clauses[index - 1]; clauses[index - 1] = clauses[index]; clauses[index] = previous;
        var previousPhotos = photos[index - 1]; photos[index - 1] = photos[index]; photos[index] = previousPhotos;
        render(index - 1);
      }, index === 0));
      actions.appendChild(button('Ниже', function () {
        var next = clauses[index + 1]; clauses[index + 1] = clauses[index]; clauses[index] = next;
        var nextPhotos = photos[index + 1]; photos[index + 1] = photos[index]; photos[index] = nextPhotos;
        render(index + 1);
      }, index === clauses.length - 1));
      actions.appendChild(button('Добавить после', function () {
        clauses.splice(index + 1, 0, ''); photos.splice(index + 1, 0, []); render(index + 1);
      }, clauses.length >= 100));
      actions.appendChild(button('Удалить пункт', function () {
        if (!confirm('Удалить пункт ' + (index + 1) + '?')) return;
        clauses.splice(index, 1); photos.splice(index, 1); render(Math.min(index, clauses.length - 1));
      }));
      block.appendChild(label); block.appendChild(input); block.appendChild(actions);
      var gallery = document.createElement('div'); gallery.className = 'contract-clause-photos';
      (photos[index] || []).forEach(function (photo, photoIndex) {
        var figure = document.createElement('div');
        var image = document.createElement('img'); image.src = photo; image.alt = 'Фото к пункту ' + (index + 1);
        figure.appendChild(image);
        figure.appendChild(button('Удалить фото', function () {
          photos[index].splice(photoIndex, 1); render();
        }));
        gallery.appendChild(figure);
      });
      block.appendChild(gallery);
      var uploadLabel = document.createElement('label'); uploadLabel.textContent = 'Добавить фотографии к пункту ' + (index + 1);
      var upload = document.createElement('input'); upload.type = 'file'; upload.multiple = true;
      upload.accept = 'image/jpeg,image/png,image/webp';
      upload.addEventListener('change', async function () {
        var files = Array.from(upload.files);
        var total = photos.reduce(function (sum, group) { return sum + group.length; }, 0);
        var bytes = photos.reduce(function (sum, group) { return sum + group.reduce(function (size, photo) { return size + photo.length; }, 0); }, 0);
        if (bytes + files.reduce(function (sum, file) { return sum + Math.ceil(file.size * 4 / 3) + 32; }, 0) > 18000000) { alert('Общий размер фотографий договора превышен. Уменьшите снимки или удалите лишние.'); upload.value = ''; return; }
        if (files.length + photos[index].length > 5 || files.length + total > 30 || files.some(function (file) {
          return file.size > 3 * 1024 * 1024 || !['image/jpeg','image/png','image/webp'].includes(file.type);
        })) { alert('До 5 фотографий на пункт и 30 на договор. JPEG, PNG или WebP до 3 МБ.'); upload.value = ''; return; }
        pending = true;
        Array.from(hidden.form.querySelectorAll('button,input[type=file]')).forEach(function (control) { control.disabled = true; });
        try {
          var loaded = await Promise.all(files.map(function (file) { return new Promise(function (resolve, reject) {
            var reader = new FileReader(); reader.onload = function () { resolve(reader.result); };
            reader.onerror = reject; reader.readAsDataURL(file);
          }); }));
          photos[index] = photos[index].concat(loaded);
        } catch (error) { alert('Не удалось загрузить фотографии. Повторите попытку.'); }
        finally {
          pending = false;
          Array.from(hidden.form.querySelectorAll('button,input[type=file]')).forEach(function (control) { control.disabled = false; });
          render();
        }
      });
      uploadLabel.appendChild(upload); block.appendChild(uploadLabel); editor.appendChild(block);
    });
    sync();
    if (typeof focusIndex === 'number' && focusIndex >= 0) {
      var target = document.getElementById('contract-clause-' + focusIndex); if (target) target.focus();
    }
  }
  document.getElementById('contract-clause-add').addEventListener('click', function () {
    if (clauses.length >= 100) return;
    clauses.push(''); photos.push([]); render(clauses.length - 1);
  });
  hidden.form.addEventListener('submit', function (event) { if (pending) event.preventDefault(); else sync(); });
  render();
}());
