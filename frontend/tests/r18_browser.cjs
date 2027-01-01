// Run after npm run build with playwright-core and Edge or CHROMIUM_PATH. All requests intercepted.
const {chromium}=require("playwright-core");
const assert=require("node:assert/strict");
const path=require("node:path");
const dist=path.resolve(__dirname,"../dist");

async function verify(browser,width) {
  const page=await browser.newPage({viewport:{width,height:850}});
  page.setDefaultTimeout(7000);
  const errors=[];
  page.on("pageerror",err=>errors.push(err.message));
  let count=0, failed=true, confirmed=false;
  let first=true, release;
  const loading=new Promise(resolve=>{release=resolve});
  await page.route("**/*",async route=>{
    const url=new URL(route.request().url()).pathname;
    if(url==="/settings") return route.fulfill({path:path.join(dist,"index.html")});
    if(url.startsWith("/assets/")) return route.fulfill({path:path.join(dist,"assets",path.basename(url))});
    if(url==="/api/v1/config/r18"&&first){
      first=false;
      await loading;
      return route.fulfill({status:503,json:{detail:"模拟状态不可用"}});
    }
    if(url==="/api/v1/config/r18") return route.fulfill({json:{
      watch:{checked_at:"2027-01-04T22:20:00Z",session:"2027-01-04",complete:0,expected:2,pairs:0,
        gaps:["2026-12-31","2027-01-04"],feeds:{SPY:"STALE",VIX:"TIMELY"},monitor:"WAITING_INPUT",
        gap_details:[
          {day:"2026-12-31",deadline:"2027-01-04T14:30:00Z",missing:{VIX:{status:"MISSING",last_status:null,last_attempt:null}}},
          {day:"2027-01-04",deadline:"2027-01-05T14:30:00Z",missing:{SPY:{status:"PENDING",last_status:"STALE",last_attempt:"2027-01-04T21:30:00Z"}}},
        ]},
      enabled:true,active:true,interval:900,revision:"r",strategy:{
        count,run_id:"run",head:count?"new":"",day:count?"2027-01-04":null,side:count?"U":null,
        state:count?"NOT_ENOUGH_OBSERVATIONS":"WAITING_INPUT"},
    }});
    if(url.endsWith("/r18/preview")){
      if(failed){failed=false;return route.fulfill({status:422,json:{detail:"模拟回执缺失"}})}
      const {row}=route.request().postDataJSON();
      assert.equal(row.nav,"9007199254740993");
      assert.equal(row.cost,null);
      const sources={VIX:"a".repeat(64),SPY:"b".repeat(64)};
      return route.fulfill({json:{token:"single",count:1,receipts:{signal_at:sources,observed:sources}}});
    }
    if(url.endsWith("/r18/confirm")){
      assert.deepEqual(route.request().postDataJSON(),{token:"single",verified:true});
      confirmed=true;count++;
      return route.fulfill({json:{monitor:"NOT_ENOUGH_OBSERVATIONS"}});
    }
    return route.abort();
  });
  await page.goto("http://127.0.0.1/settings");
  const button=name=>page.getByRole("button",{name,exact:true});
  await button("R18 前瞻采集").click();
  await page.getByRole("status",{name:"加载中"}).first().waitFor();
  release();
  await page.getByText("模拟状态不可用").waitFor();
  await button("重试").click();
  await page.getByText("等待首日观测").waitFor();
  const gaps=page.locator(".receipt-gaps");
  await gaps.locator("summary").focus();
  await page.keyboard.press("Enter");
  await gaps.locator("li").first().waitFor();
  assert.match(await gaps.locator("li").first().innerText(),/SPY.*等待采集[\s\S]*行情过旧/);
  assert.match(await gaps.locator("li").last().innerText(),/已截止[\s\S]*VIX[\s\S]*尚无采集尝试/);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  const toggle=page.locator(".r18-review summary");
  await toggle.focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(()=>document.activeElement.name),"side");
  await page.selectOption("[name=side]","U");
  for(const [key,value] of Object.entries({
    day:"2027-01-04",source:"隔离样本",signal_at:"2026-12-31T22:00:00Z",observed:"2027-01-04T22:00:00Z",
    nav:"9007199254740993",trade:"0",new_debt:"0",gross_bp:"10000",p:"0",b0:"0",b2:"0",rf:"0",turnover:"0"
  })) await page.fill("[name="+key+"]",value);
  await button("预览观测").click();
  await page.getByText("模拟回执缺失").waitFor();
  await button("预览观测").click();
  const confirm=button("确认并评估");
  await confirm.waitFor();
  assert(await confirm.isDisabled());
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.locator(".r18-check input").check();
  await confirm.click();
  await page.getByText("样本积累中").waitFor();
  assert(confirmed&&count===1);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log(width,"PASS");
}

(async()=>{
  const browser=await chromium.launch(process.env.CHROMIUM_PATH ? {executablePath:process.env.CHROMIUM_PATH} : {channel:"msedge"});
  try {
    for(const width of [1440,768,390,320]) await verify(browser,width);
  } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
