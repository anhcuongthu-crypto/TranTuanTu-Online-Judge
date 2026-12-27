const CACHE='trantu-offline-v1', PAGE='/static/trantu-offline.html';
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.add(PAGE)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{const r=e.request,u=new URL(r.url);if(r.method!=='GET'||u.origin!==location.origin)return;
if(u.pathname===PAGE){e.respondWith(caches.open(CACHE).then(async c=>{try{const res=await fetch(r);if(res.ok)await c.put(PAGE,res.clone());return res}catch(_){return await c.match(PAGE)||Response.error()}}));}
else if(r.mode==='navigate')e.respondWith(fetch(r).catch(()=>Response.redirect(new URL(PAGE,self.location.origin).href,302)));
});