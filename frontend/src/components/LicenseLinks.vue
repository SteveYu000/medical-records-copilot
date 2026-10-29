<!-- SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and contributors -->
<!-- SPDX-License-Identifier: AGPL-3.0-only -->
<template>
  <section class="license-links" aria-label="开源许可与对应源码">
    <strong>开源许可与对应源码</strong>
    <nav aria-label="源码与许可证下载">
      <a href="/source.tar.gz" download>下载本版本对应源码</a>
      <a href="/LICENSE.txt" target="_blank" rel="noopener">AGPL-3.0 许可证</a>
      <a href="/THIRD_PARTY_NOTICES.txt" target="_blank" rel="noopener">第三方声明</a>
      <a href="/COPYRIGHT.txt" target="_blank" rel="noopener">版权说明</a>
    </nav>
    <p>© 2026 SteveYu000、happiness-hash 和所有贡献者。</p>
    <p>原创代码采用 AGPL-3.0-only，第三方组件保留各自许可。软件按现状提供，不附带任何担保；以上文件无需登录即可下载。</p>
  </section>
</template>

<style scoped>
.license-links { margin-top: 20px; padding: 16px; border: 1px solid #d7dfeb; border-radius: 8px; background: #f8faff; color: #334b70; text-align: left; }
.license-links > strong { display: block; font-size: 14px; line-height: 1.6; }
.license-links > nav { display: flex; flex-wrap: wrap; gap: 10px 16px; margin: 10px 0; }
.license-links > nav a { color: #174ac2; font-size: 13px; text-decoration: underline; text-underline-offset: 3px; padding: 5px 0; }
.license-links > p { margin: 8px 0 0; font-size: 12px; line-height: 1.8; overflow-wrap: anywhere; }
</style>
