---
title: Censorship-free DNS
date: 2026-12-18T01:00:00Z
authors: erik
---

As Belgium and Europe as a whole double down on increased internet censorship through private DNS blocklists, Freepod switches to running its own DNS infrastructure to safeguard users' access to a free and open internet. 

![A browser at http://rt.com showing a large red STOP sign above a notice in Dutch: "You are being redirected to this stop page because the website you are trying to visit offers content that is considered illegal under Belgian law. If you are the administrator or owner of this website and believe this measure was taken wrongly, you can report it."](./stop.webp)

<!-- truncate -->

European governments appear to be normalizing internet censorship more and more with courts in both France and Belgium ruling that neutral public DNS resolvers offered by Quad9, Cloudflare and Cisco must implement and enforce blocking of privately curated lists, imposed by court orders, with no public review. As these companies rightfully refuse, they are now forced to exit these countries, leaving citizens with less access to an unobstructed internet.

* https://quad9.net/news/blog/au-revoir-france/
* https://blog.cloudflare.com/1111-withdrawal-from-belgium/
* https://torrentfreak.com/opendns-quits-belgium-under-threat-of-piracy-blocks-or-fines-of-e100k-per-day-250416/

Freepod operates from Belgium and relied on these public, unfiltered resolvers and so it too was affected by these developments.

Like any device or service connected to the internet, Freepod relies on reliable DNS service for its own operation. However, as a hosting platform, Freepod's responsibility further extends to also providing that to the applications and code that users and developers deploy and run on its platform.

We believe the government has no business operating non-public blocklists of domains and servers on the internet and forcing internet providers to implement them. These lists being private raises serious questions on what's on them, who decides what should go on them, or what kind of yardstick is applied when adding entries. It's also unclear how to discover and appeal mistakes.

Even if there was democratic support for internet censorship among the population, the lack of public accountability of the current implementation certainly is not democratic.

We also believe DNS is a rather poor instrument for this purpose as it lacks the necessary granularity in many cases. When a public hosting platform hosts content from many individual users all under one domain (think GitHub, social media, or a CDN), blocking a domain for problematic content from one user can cut the reach of millions of other users as quiet collateral damage that victims are not informed about.

The consequence of these government policies is that public nameservers and those run by the large ISPs in Belgium and all other European countries can no longer be expected to provide access to a free and open internet.

DNS is part of the core infrastructure of the internet. The internet has become a utility of modern life and utilities must be neutral in their operation.   

# Overreach, human error and incompetence

Internet censorship in Belgium appears to have its origins in industry lobbying the government to wield it as a tool to combat online piracy, but it has since grown to encompass several classes of content managed through different channels. This includes gambling, malware/fraud and politically motivated content (the EU doesn't allow you to access Russian media like rt.com). Almost all of these lists are secret.

The concerns around overly broad strokes and mistakes that cause considerable collateral damage aren't hypothetical and Europe has a long list of self-inflicted scars:

* https://www.heise.de/en/news/Belgian-court-orders-blocking-of-the-Internet-Archive-s-Open-Library-10507902.html
* https://blog.cloudflare.com/consequences-of-ip-blocking
* https://dl.ifip.org/db/conf/cnsm/cnsm2025/1571168639.pdf
* https://www.techradar.com/vpn/vpn-privacy-security/cloudflare-wants-to-fix-spains-blocking-of-illegal-football-streams-ahead-of-next-laliga-season

Note that some cases go beyond DNS blocking and into IP-level blocking. Behavior for which the West is often quick to judge China's Great Firewall.

# Escaping government censorship

DNS is a hierarchical system with a small number of "root nameservers" at the top. When you ask your local nameserver to resolve `news.freepod.eu`, it does so one element at a time, first asking a root nameserver which server(s) handle the `.eu` TLD. It then queries that server for `freepod.eu` and gets sent to [deSEC.io](https://deSEC.io), which is the provider that hosts the freepod domain. Asked for `news.freepod.eu`, deSEC then returns `93.92.23.110 / 2a0f:69c0:0:b500::170`.

```
$ dig +trace +nodnssec news.freepod.eu
; <<>> DiG 9.20.31 <<>> +trace +nodnssec news.freepod.eu
.			6933	IN	NS	c.root-servers.net.
;; Received 811 bytes from 127.0.0.53#53(127.0.0.53) in 0 ms

eu.			172800	IN	NS	si.dns.eu.
eu.			172800	IN	NS	w.dns.eu.
eu.			172800	IN	NS	x.dns.eu.
eu.			172800	IN	NS	y.dns.eu.
eu.			172800	IN	NS	be.dns.eu.
;; Received 350 bytes from 2001:500:2::c#53(c.root-servers.net) in 13 ms

freepod.eu.		86400	IN	NS	ns2.desec.org.
freepod.eu.		86400	IN	NS	ns1.desec.io.
;; Received 125 bytes from 193.2.221.62#53(si.dns.eu) in 31 ms

news.freepod.eu.	900	IN	A	93.92.23.110
;; Received 88 bytes from 45.54.76.1#53(ns1.desec.io) in 17 ms
```

This distributed, recursive, hierarchical system is largely beyond the reach of industry and government filtering ([though they've tried](https://www.rollingstone.com/politics/politics-news/ukraine-unplug-russia-internet-denied-icann-1315816/)).

To ensure access to uncensored DNS, Freepod now runs its own DNS resolvers. A cluster of three highly available servers running [Unbound](https://github.com/NLnetLabs/unbound) that resolve all queries directly from the internet's root nameservers. All queries made by application pods also run through these unfiltered servers automatically, so developers don't need to take any action. 

So if your projects appreciate access to a free and open internet, whether you're doing online research, need to access The Internet Archive's Open Library, or politically sensitive content, Freepod will support you.

Freepod hosting for agentic and artisanal developers: https://freepod.dev
