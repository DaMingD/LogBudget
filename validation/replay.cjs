const fs = require("fs"),
  vm = require("vm");
for (const v of ["base", "head"]) {
  let src = fs
    .readFileSync("50" + v + ".js", "utf8")
    .replace(/^import .*$/gm, "")
    .replace("export default DatadogLoggingService;", "DatadogLoggingService");
  let mock = () => ({
      init(x) {
        this.opts = x;
      },
      setGlobalContextProperty() {},
    }),
    datadogLogs = mock(),
    datadogRum = mock();
  let Service = vm.runInNewContext(src, {
    datadogLogs,
    datadogRum,
    NewRelicLoggingService: class {
      setCustomAttribute() {}
    },
    process: {
      env: {
        DATADOG_APPLICATION_ID: "test",
        DATADOG_CLIENT_TOKEN: "local",
        DATADOG_LOGS_SESSION_SAMPLE_RATE: "100",
      },
    },
    require: () => ({ version: "test" }),
  });
  for (const on of [false, true]) {
    new Service({
      config: { IGNORED_ERROR_REGEX: on ? /^widget/ : undefined },
    });
    for (const [key, sdk] of Object.entries({
      logs: datadogLogs,
      rum: datadogRum,
    })) {
      const events = Array.from({ length: 100 }, (_, i) => {
        let message = i < 80 ? "widget noise" : "checkout failed";
        return key === "logs"
          ? { status: "error", message }
          : { type: "error", error: { message } };
      });
      const f = sdk.opts.beforeSend;
      const left = events.filter((e) => !f || f(e) !== false);
      const out = left.map((e) => JSON.stringify(e) + "\n").join("");
      console.log(
        key,
        on,
        v,
        left.length,
        out.length,
        left.filter((x) => JSON.stringify(x).includes("checkout")).length,
      );
      fs.writeFileSync(key + on + v + ".log", out);
    }
  }
}
