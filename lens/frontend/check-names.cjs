// names used but never defined or imported, in every page file: part of `npm run build` (2026-12-31: a missing import built fine and left the quant page blank)
const path=require("path"),fs=require("fs"),root=__dirname,R=m=>require(require.resolve(m,{paths:[root]}));
const babel=R("@babel/core"),dir=path.join(root,"src");let bad=0,n=0;
const ok=new Set([...Object.getOwnPropertyNames(globalThis),..."window document navigator localStorage sessionStorage location history innerWidth innerHeight matchMedia requestAnimationFrame cancelAnimationFrame getComputedStyle IntersectionObserver ResizeObserver MutationObserver FileReader Image Audio Notification alert confirm addEventListener removeEventListener scrollTo HTMLElement HTMLSelectElement HTMLTextAreaElement HTMLInputElement FocusEvent Element Node KeyboardEvent MouseEvent CustomEvent EventSource XMLSerializer DOMParser screen open caches self undefined arguments CSS devicePixelRatio print".split(" ")]);
(function walk(d){for(const f of fs.readdirSync(d,{withFileTypes:true})){const p=path.join(d,f.name);if(f.isDirectory())walk(p);else if(/\.jsx?$/.test(f.name)){n++;
 const ast=babel.parseSync(fs.readFileSync(p,"utf8"),{filename:p,configFile:false,babelrc:false,parserOpts:{plugins:["jsx"]},sourceType:"module"});
 babel.traverse(ast,{Program(x){for(const[k,v]of Object.entries(x.scope.globals))if(!ok.has(k)&&!/^[a-z]/.test(v.type==="JSXIdentifier"?k:"")){bad++;console.log(f.name+":"+(v.loc&&v.loc.start.line)+" "+k)}}});}}})(dir);
console.log(n+" files, "+bad+" undefined names");
if(bad)process.exit(1);
