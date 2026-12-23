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
      document.querySelector('[data-todo-id="'+id+'"]').classList.toggle('is-done',select.value==='done');
      var item=config.items.find(function(t){return t.id===id;});if(item)item.status=select.value;
    }catch(e){select.value=old;showTuningNotice(e.message,false);}finally{select.disabled=false;}
  };
})();
