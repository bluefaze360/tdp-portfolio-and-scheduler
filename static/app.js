async function loadServices() {
  const response = await fetch('/api/services');
  const services = await response.json();
  const serviceList = document.getElementById('service-list');

  services.forEach((service) => {
    const item = document.createElement('li');
    item.textContent = service;
    serviceList.appendChild(item);
  });
}

async function submitContactForm(event) {
  event.preventDefault();
  const form = event.target;
  const status = document.getElementById('form-status');

  const payload = {
    name: form.name.value.trim(),
    email: form.email.value.trim(),
    phone: form.phone.value.trim(),
    project_type: form.project_type.value,
    message: form.message.value.trim(),
  };

  const response = await fetch('/api/contact', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  const data = await response.json();

  if (!response.ok) {
    status.textContent = data.error || 'Could not submit request.';
    return;
  }

  status.textContent = `${data.message} Reference #${data.lead_id}`;
  form.reset();
}

document.getElementById('contact-form').addEventListener('submit', submitContactForm);
document.getElementById('year').textContent = new Date().getFullYear();
loadServices();
