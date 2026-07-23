import {describe,expect,it} from "vitest";import {cumulative,deriveQualityStatus,drawdowns,evidenceGrade,filterDates,formatMetric,normalize,numberOrNull,riskUtilization,safePage} from "../lib/metrics";
describe("dashboard metrics",()=>{
 it("preserves missing data",()=>{expect(numberOrNull("")).toBeNull();expect(formatMetric(null)).toBe("Unavailable")});
 it("formats signed values",()=>expect(formatMetric(-.0123,"percent")).toBe("-1.23%"));
 it("calculates cumulative returns",()=>{const x=cumulative([.1,-.1]);expect(x[0]).toBeCloseTo(.1);expect(x[1]).toBeCloseTo(-.01)});
 it("calculates drawdown",()=>expect(drawdowns([100,110,99])[2]).toBeCloseTo(-.1));
 it("normalizes",()=>expect(normalize([100,110])).toEqual([1,1.1]));
 it("filters inclusive dates",()=>expect(filterDates([{date:"2020-01-01"},{date:"2020-02-01"}],"2020-02-01")).toHaveLength(1));
 it("maps accepted evidence conservatively",()=>expect(evidenceGrade("0.2")).toBe("Rejected"));
 it("computes limit use",()=>expect(riskUtilization(-.05,.1)).toBe(.5));
 it("derives warning from real events",()=>expect(deriveQualityStatus([{severity:"warning"}])).toBe("Warning"));
 it("bounds pagination",()=>expect(safePage("99",20,10)).toBe(2));
});
