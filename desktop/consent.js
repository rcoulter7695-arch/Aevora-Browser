// Aevora cosmetic cookie-consent banner hider.
// Hides known consent-management banners only. It does not click buttons,
// change consent choices, or delete cookies. Sites that use other tools
// or custom banners still show their banner.
(function () {
  try {
    if (window.top !== window) return;
    var selectors = [
      '#onetrust-banner-sdk', '#onetrust-consent-sdk', '.onetrust-pc-dark-filter',
      '#CybotCookiebotDialog', '#CybotCookiebotDialogBodyUnderlay',
      '#qc-cmp2-container', '.qc-cmp2-container',
      '#truste-consent-track', '#truste-consent-content', '.truste_overlay',
      '#didomi-host', '.didomi-popup-container', '#didomi-popup',
      '#usercentrics-root', '#usercentrics-cmp-ui',
      '.cky-consent-container', '#cookieyes', '.cky-overlay',
      '#osano-cm-window', '.osano-cm-window',
      '.klaro .cookie-modal', '.klaro .cookie-notice',
      '#cookie-notice', '#cn-banner', '#cookie-bar',
      '#cookie-law-info-bar', '.cli-modal-backdrop',
      '#BorlabsCookieBox', '#BorlabsCookieBoxBackdrop',
      '#tarteaucitronRoot', '#tarteaucitronAlertBig',
      '#cmpbox', '#cmpbox2', '#CMPWrapper',
      '#iubenda-cs-banner', '.iubenda-cs-container',
      '#axeptio_overlay', '.axeptio_overlay',
      '[id^="sp_message_container_"]', '#sp_message_iframe_',
      '#pg-root.lightbox-host', '.message-prompt',
      '#eu-cookie-consent', '.cookie-consent-banner', '#cookieConsent',
      '#gdpr-banner', '.gdpr-banner', '#ccc-overlay', '#ccc',
      '.cc-window.cc-banner', '.cc-revoke', '#cookielaw-banner'
    ];
    var css = selectors.join(',') + '{display:none!important}';
    function inject() {
      if (!document.head || document.getElementById('aevora-consent-style')) return;
      var style = document.createElement('style');
      style.id = 'aevora-consent-style';
      style.textContent = css;
      document.head.appendChild(style);
    }
    inject();
    if (!document.head) {
      document.addEventListener('DOMContentLoaded', inject, { once: true });
    }
  } catch (e) {}
})();
