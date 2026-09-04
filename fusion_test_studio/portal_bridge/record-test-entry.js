/* Conflict-safe portal bridge. It opens the local signed agent UI; it does not
   call localhost APIs cross-origin or treat query parameters as authorization. */
(function () {
  const AGENT_URL = 'http://127.0.0.1:8090/?action=record';
  window.InfoBeansRecorderBridge = Object.freeze({
    openRecorder: function () {
      const popup = window.open(AGENT_URL, 'infobeans-recorder', 'width=1280,height=850');
      if (!popup) throw new Error('Allow pop-ups to open the InfoBeans Recorder Agent');
      return popup;
    },
    mount: function (container) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'primary';
      button.textContent = 'Record a test';
      button.addEventListener('click', () => this.openRecorder());
      container.appendChild(button);
      return button;
    }
  });
})();

