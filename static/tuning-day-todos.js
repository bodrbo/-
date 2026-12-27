(function(){
  'use strict';
  var config=JSON.parse(document.getElementById('day-todos-data').textContent);
  var form=document.getElementById('dayTodoForm'),modal=document.getElementById('dayTodoModal'),current=null,saving=false;
  function error(message){var box=document.getElementById('dayTodoError');box.textContent=message||'';box.hidden=!message;}
  function close(){modal.hidden=true;document.body.classList.remove('schedule-modal-open');}
  document.querySelectorAll('[data-todo-close]').forEach(function(b){b.onclick=close;});
  document.addEventListener('keydown',function(e){if(e.key==='Escape')close();});
  window.openDayTodo=function(id){
    current=config.items.find(function(t){return t.id===id;})||null;
    form.reset();error('');
    ['title','comment','start_time','planned_hours','rate'].forEach(function(k){form.elements[k].value=current&&current[k]!=null?current[k]:'';});
    if (form.elements.rate.value === '0') form.elements.rate.value = '';
    form.elements.employee_name.value=current?current.employee_name:config.employee;
    form.elements.work_date.value=current?current.work_date:config.day;
    modal.hidden=false;document.body.classList.add('schedule-modal-open');form.elements.title.focus();
  };
  async function post(url,data){
    var response=await fetch(url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    var result=await response.json();if(!response.ok||!result.ok)throw new Error(result.message||'Не удалось сохранить дело.');return result;
  }
  form.onsubmit=async function(e){
    e.preventDefault();if(saving)return;saving=true;error('');
    var data=Object.fromEntries(new FormData(form));
    try{await post(config.create_url+(current?'/'+current.id:''),data);location.reload();}
    catch(e){error(e.message);saving=false;}
  };
  window.changeDayTodoStatus=async function(select,id){
    var old=select.dataset.saved;select.disabled=true;
    try{await post('/schedule/tuning/tasks/'+id+'/status',{status:select.value});select.dataset.saved=select.value;
      var card=document.querySelector('[data-todo-id="'+id+'"]');
      ['pending','accepted','in_progress','done','rejected'].forEach(function(status){card.classList.toggle('status-'+status,status===select.value);});
      card.classList.toggle('is-done',select.value==='done');
      var item=config.items.find(function(t){return t.id===id;});if(item)item.status=select.value;
    }catch(e){select.value=old;showTuningNotice(e.message,false);}finally{select.disabled=false;}
  };

  var list=document.getElementById('dayTodoList'),orderSaving=false,drag=null,scrollFrame=0;
  var orderNotice=document.getElementById('dayTodoOrderNotice');
  function cards(){return Array.from(list.querySelectorAll('[data-todo-id]'));}
  function renumber(){cards().forEach(function(card,i){card.querySelector('.day-todo-number').textContent=i+1;});}
  async function saveOrder(before,focusHandle){
    var after=cards();
    if(after.every(function(card,i){return card===before[i];}))return;
    orderSaving=true;list.setAttribute('aria-busy','true');
    list.querySelectorAll('.day-todo-drag').forEach(function(b){b.disabled=true;});
    orderNotice.textContent='Сохраняем порядок…';
    try{
      await post(config.reorder_url,{employee_name:config.employee,work_date:config.day,
        task_ids:after.map(function(card){return Number(card.dataset.todoId);})});
      orderNotice.textContent='Порядок сохранён.';
    }catch(e){before.forEach(function(card){list.appendChild(card);});renumber();orderNotice.textContent=e.message;showTuningNotice(e.message,false);}
    finally{orderSaving=false;list.removeAttribute('aria-busy');list.querySelectorAll('.day-todo-drag').forEach(function(b){b.disabled=false;});if(focusHandle)focusHandle.focus();}
  }
  function placeAtPointer(){
    if(!drag||!drag.moved)return;
    var target=cards().find(function(card){var r=card.getBoundingClientRect();return drag.y>=r.top&&drag.y<=r.bottom;});
    if(target&&target!==drag.card){
      var box=target.getBoundingClientRect();
      list.insertBefore(drag.card,drag.y<box.top+box.height/2?target:target.nextSibling);renumber();
    }
  }
  function autoScroll(){
    if(!drag||!drag.moved)return;
    var edge=60,step=drag.y<edge?-12:drag.y>window.innerHeight-edge?12:0;
    if(step){window.scrollBy(0,step);placeAtPointer();}
    scrollFrame=requestAnimationFrame(autoScroll);
  }
  list.addEventListener('pointerdown',function(e){
    var handle=e.target.closest('.day-todo-drag');
    if(!handle||orderSaving||drag||e.button!==0)return;
    e.preventDefault();handle.focus();
    drag={card:handle.closest('[data-todo-id]'),handle:handle,id:e.pointerId,y:e.clientY,startY:e.clientY,before:cards(),moved:false};
    list.setPointerCapture(e.pointerId);
  });
  list.addEventListener('pointermove',function(e){
    if(!drag||drag.id!==e.pointerId)return;
    drag.y=e.clientY;
    if(!drag.moved&&Math.abs(drag.y-drag.startY)>5){
      drag.moved=true;drag.card.classList.add('is-dragging');scrollFrame=requestAnimationFrame(autoScroll);
    }
    placeAtPointer();
  });
  function finishDrag(e,cancelled){
    if(!drag||drag.id!==e.pointerId)return;
    var currentDrag=drag;drag=null;cancelAnimationFrame(scrollFrame);
    currentDrag.card.classList.remove('is-dragging');
    if(list.hasPointerCapture(e.pointerId))list.releasePointerCapture(e.pointerId);
    if(cancelled){currentDrag.before.forEach(function(card){list.appendChild(card);});renumber();}
    else if(currentDrag.moved)saveOrder(currentDrag.before);
  }
  list.addEventListener('pointerup',function(e){finishDrag(e,false);});
  list.addEventListener('pointercancel',function(e){finishDrag(e,true);});
  list.addEventListener('lostpointercapture',function(e){finishDrag(e,true);});
  list.addEventListener('keydown',function(e){
    var handle=e.target.closest('.day-todo-drag');
    if(!handle||orderSaving||drag||!['ArrowUp','ArrowDown'].includes(e.key))return;
    e.preventDefault();var before=cards(),card=handle.closest('[data-todo-id]'),i=before.indexOf(card);
    if(e.key==='ArrowUp'&&i>0)list.insertBefore(card,before[i-1]);
    else if(e.key==='ArrowDown'&&i<before.length-1)list.insertBefore(card,before[i+1].nextSibling);
    renumber();handle.focus();saveOrder(before,handle);
  });
})();
