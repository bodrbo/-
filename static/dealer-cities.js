(function () {
  var dialog = document.getElementById('dealerCityDialog');
  var search = dialog.querySelector('input');
  var results = dialog.querySelector('.dealer-city-results');
  var status = dialog.querySelector('[role="status"]');
  var cities = JSON.parse(document.getElementById('dealerCitiesData').textContent);
  var selectCity;

  function normalize(value) {
    return value.toLowerCase().replace(/ё/g, 'е').replace(/[,\s-]+/g, ' ').trim();
  }
  cities.forEach(function (city) {
    city.search = normalize(city.city + ' ' + city.region);
  });
  function filter() {
    var query = normalize(search.value);
    var words = query.split(' ');
    var matches = cities.filter(function (city) {
      return words.every(function (word) { return city.search.includes(word); });
    });
    if (query) {
      matches.sort(function (a, b) {
        return a.search.indexOf(words[0]) - b.search.indexOf(words[0]);
      });
    }
    results.textContent = '';
    matches.slice(0, 60).forEach(function (city) {
      var button = document.createElement('button');
      button.type = 'button';
      button.textContent = city.city;
      if (city.region !== city.city) {
        var region = document.createElement('span');
        region.textContent = city.region;
        button.appendChild(region);
      }
      button.addEventListener('click', function () {
        selectCity(city);
        dialog.close();
      });
      results.appendChild(button);
    });
    results.scrollTop = 0;
    status.textContent = !matches.length ? 'Город не найден. Проверьте название.' :
      matches.length > 60 ? 'Показаны первые 60 из ' + matches.length + '. Уточните поиск.' : '';
  }
  search.addEventListener('input', filter);
  search.addEventListener('keydown', function (event) {
    if (event.key === 'ArrowDown' && results.firstElementChild) {
      event.preventDefault();
      results.firstElementChild.focus();
    } else if (event.key === 'Enter' && results.childElementCount === 1) {
      event.preventDefault();
      results.firstElementChild.click();
    }
  });
  results.addEventListener('keydown', function (event) {
    if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      event.preventDefault();
      var next = event.key === 'ArrowUp' ? event.target.previousElementSibling || search : event.target.nextElementSibling;
      if (next) next.focus();
    }
  });
  dialog.querySelector('.photo-modal-close').addEventListener('click', function () { dialog.close(); });
  window.dealerCities = {
    find: function (id) { return cities.find(function (city) { return city.id === id; }); },
    open: function (onSelect) {
      selectCity = onSelect;
      search.value = '';
      filter();
      dialog.showModal();
      search.focus();
    }
  };
})();
