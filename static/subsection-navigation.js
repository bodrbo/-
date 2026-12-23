(function () {
  'use strict';
  var desktop = window.matchMedia('(min-width: 1101px)');
  var sidebar = document.querySelector('.desktop-sidebar');
  var mainNav = document.getElementById('mainNav');
  var flyout = sidebar && sidebar.querySelector('[data-sidebar-subsections]');
  var groups = new Map();
  var disclosures = [];
  var pageMenus = Array.from(document.querySelectorAll('nav[data-default-section], nav.partner-request-tabs'))
    .filter(function (nav) { return !nav.closest('[data-sidebar-subsections]'); });

  if (flyout && mainNav) {
    flyout.querySelectorAll('nav[data-default-section]').forEach(function (nav) {
      var section = nav.dataset.defaultSection;
      var entry = mainNav.querySelector('[data-section-entry="' + section + '"]');
      if (!entry || nav.querySelectorAll('a').length < 2) return;
      groups.set(section, { nav: nav, entry: entry });
      nav.hidden = true;
      nav.id = 'sidebar-subsections-' + section;
    });
  }

  function activeLink(nav) {
    return nav.querySelector('[aria-current="page"], a.active');
  }

  groups.forEach(function (group, section) {
    if (!group.entry.classList.contains('active')) return;
    var active = pageMenus.filter(function (nav) { return nav.dataset.defaultSection === section; })
      .map(activeLink).filter(Boolean).pop();
    group.nav.querySelectorAll('a').forEach(function (link) {
      var selected = active ? link.href === active.href : link.href === window.location.href;
      link.classList.toggle('active', selected);
      if (selected) link.setAttribute('aria-current', 'page');
    });
  });

  function packMenus(menus, group) {
    var first = menus[0];
    var block = first.closest('.sub-tabs-collapsible');
    var panel;
    if (block) {
      panel = block.querySelector('.sub-tabs-panel');
    } else {
      block = document.createElement('details');
      block.className = 'subsection-disclosure';
      block.open = desktop.matches;
      disclosures.push(block);
      var summary = document.createElement('summary');
      var label = document.createElement('strong');
      var active = menus.map(activeLink).filter(Boolean).pop();
      var text = active && active.cloneNode(true);
      if (text) text.querySelectorAll('b, strong').forEach(function (count) { count.remove(); });
      label.textContent = text ? text.textContent.trim() : 'Подразделы';
      var action = document.createElement('span');
      action.textContent = 'Выбрать раздел';
      summary.append(label, action);
      panel = document.createElement('div');
      block.append(summary, panel);
      first.before(block);
    }
    menus.forEach(function (nav) {
      if (nav.parentElement !== panel) panel.appendChild(nav);
    });
    if (group) {
      block.classList.add('subsections-in-sidebar');
      var existingLinks = new Set(menus.flatMap(function (nav) {
        return Array.from(nav.querySelectorAll('a'), function (link) { return link.href; });
      }));
      var extra = group.nav.cloneNode(true);
      extra.removeAttribute('id');
      extra.hidden = false;
      extra.querySelectorAll('a').forEach(function (link) {
        if (existingLinks.has(link.href)) link.remove();
      });
      if (extra.querySelector('a')) panel.appendChild(extra);
    }
  }

  var bySection = new Map();
  pageMenus.forEach(function (nav) {
    var section = nav.dataset.defaultSection;
    if (!section) { packMenus([nav]); return; }
    if (!bySection.has(section)) bySection.set(section, []);
    bySection.get(section).push(nav);
  });
  bySection.forEach(function (menus, section) {
    packMenus(menus, groups.get(section));
  });
  var main = document.querySelector('main');
  groups.forEach(function (group, section) {
    if (!main || bySection.has(section) || !group.entry.classList.contains('active')) return;
    var menu = group.nav.cloneNode(true);
    menu.removeAttribute('id');
    menu.hidden = false;
    main.prepend(menu);
    packMenus([menu], group);
  });
  function updateDisclosures() {
    disclosures.forEach(function (block) { block.open = desktop.matches; });
  }
  if (desktop.addEventListener) desktop.addEventListener('change', updateDisclosures);
  else desktop.addListener(updateDisclosures);

  if (!flyout || !groups.size) return;
  var opened = null;
  var closeTimer;

  function position() {
    if (!opened) return;
    var y = opened.entry.getBoundingClientRect().top;
    flyout.style.top = Math.max(8, Math.min(y, window.innerHeight - flyout.offsetHeight - 8)) + 'px';
  }
  function close(restoreFocus) {
    window.clearTimeout(closeTimer);
    if (!opened) return;
    var entry = opened.entry;
    entry.setAttribute('aria-expanded', 'false');
    opened.nav.hidden = true;
    flyout.hidden = true;
    opened = null;
    if (restoreFocus) entry.focus();
  }
  function askToClose() {
    window.clearTimeout(closeTimer);
    closeTimer = window.setTimeout(function () {
      if (!document.querySelector('.start-page-menu:not([hidden])')) close(false);
    }, 160);
  }
  function open(group) {
    if (!desktop.matches) return;
    window.clearTimeout(closeTimer);
    if (opened === group) return;
    if (opened) close(false);
    opened = group;
    group.entry.setAttribute('aria-expanded', 'true');
    group.nav.hidden = false;
    flyout.hidden = false;
    position();
  }
  function updateEntries() {
    close(false);
    groups.forEach(function (group) {
      group.entry.classList.toggle('has-subsections', desktop.matches);
      if (desktop.matches) {
        group.entry.setAttribute('aria-controls', group.nav.id);
        group.entry.setAttribute('aria-expanded', 'false');
        group.entry.setAttribute('aria-keyshortcuts', 'ArrowRight');
      } else {
        group.entry.removeAttribute('aria-controls');
        group.entry.removeAttribute('aria-expanded');
        group.entry.removeAttribute('aria-keyshortcuts');
      }
    });
  }
  groups.forEach(function (group) {
    group.entry.addEventListener('pointerenter', function (event) {
      if (event.pointerType !== 'touch') open(group);
    });
    group.entry.addEventListener('pointerleave', function () {
      if (opened === group && !flyout.contains(document.activeElement)) askToClose();
    });
    group.entry.addEventListener('keydown', function (event) {
      if (desktop.matches && event.key === 'ArrowRight') {
        event.preventDefault();
        open(group);
        group.nav.querySelector('a').focus();
      }
    });
    group.entry.addEventListener('click', function (event) {
      if (desktop.matches && window.matchMedia('(hover: none)').matches &&
          event.detail > 0 && opened !== group) {
        event.preventDefault();
        open(group);
      }
    });
  });
  flyout.addEventListener('pointerenter', function () { window.clearTimeout(closeTimer); });
  flyout.addEventListener('pointerleave', function () {
    if (!flyout.contains(document.activeElement)) askToClose();
  });
  document.addEventListener('focusin', function (event) {
    if (opened && event.target !== opened.entry && !flyout.contains(event.target) &&
        !event.target.closest('.start-page-menu')) close(false);
  });
  document.addEventListener('pointerdown', function (event) {
    if (opened && !sidebar.contains(event.target) && !event.target.closest('.start-page-menu')) close(false);
  });
  document.addEventListener('keydown', function (event) {
    if (!opened || event.defaultPrevented || event.target.closest('.start-page-menu')) return;
    if (event.key === 'Escape' || (event.key === 'ArrowLeft' && flyout.contains(event.target))) {
      event.preventDefault();
      close(true);
    }
  });
  mainNav.addEventListener('scroll', function () { close(false); }, { passive: true });
  window.addEventListener('resize', position);
  if (desktop.addEventListener) desktop.addEventListener('change', updateEntries);
  else desktop.addListener(updateEntries);
  updateEntries();
})();
