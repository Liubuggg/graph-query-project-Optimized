// Clash Verge Rev profile script.
// Keep BUAA/ACT VPN traffic outside the proxy while preserving the
// subscription's existing proxy rules for all other destinations.

function main(config, profileName) {
  const actDirectRules = [
    "DOMAIN-SUFFIX,act.buaa.edu.cn,DIRECT",
    "DOMAIN-SUFFIX,buaa.edu.cn,DIRECT",
    "IP-CIDR,172.29.0.0/16,DIRECT,no-resolve",
    "IP-CIDR,192.168.5.0/24,DIRECT,no-resolve",
    "IP-CIDR,219.224.171.0/24,DIRECT,no-resolve",
  ];

  config.rules = actDirectRules.concat(config.rules || []);

  config.dns = config.dns || {};

  // 172.29.0.0/16 is used by the ACT internal network. It must not also be
  // used as Mihomo's Fake-IP pool.
  config.dns["fake-ip-range"] = "198.18.0.1/16";

  const currentFilter = config.dns["fake-ip-filter"] || [];
  const actFilter = ["+.act.buaa.edu.cn", "+.buaa.edu.cn"];
  config.dns["fake-ip-filter"] = Array.from(
    new Set(currentFilter.concat(actFilter)),
  );

  // DIRECT domains should use the system resolver so that EasyConnect can
  // supply the private ACT DNS answers while the VPN is connected.
  config.dns["direct-nameserver"] = ["system"];
  config.dns["direct-nameserver-follow-policy"] = false;

  return config;
}
