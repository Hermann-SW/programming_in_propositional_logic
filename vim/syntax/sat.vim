" Vim syntax file
" Language:    Programming in Propositional Logic (.sat) — IAI-TR-93-3 DSL
" Maintainer:  PIPL

if exists("b:current_syntax")
  finish
endif

" Comments
syn keyword satTodo      contained TODO FIXME NOTE XXX
syn match   satComment   "#.*$" contains=satTodo

" Strings & numbers
syn region  satString    start=+"+ skip=+\\.+ end=+"+
syn region  satString    start=+'+ skip=+\\.+ end=+'+
syn match   satNumber    "\<\d\+\>"

" Declarations & metadata
syn keyword satDecl      problem param let show

" Quantifiers
syn keyword satQuant     AND OR forall exists

" Chapter 2 aggregates
syn keyword satAggregate at_most_one at_least_one exactly_one none all

" Logical, set, and generator keywords
syn keyword satLogicOp   and or not xor
syn keyword satKeyword   in as where union intersect diff

" Boolean constants
syn keyword satBoolean   true false

" Built-in functions
syn keyword satBuiltin   min max abs bitlen ceil_log2 bit binary len
syn keyword satBuiltin   N N_in N_out inc adj_edges cycles edge arc

" Built-in graph / instance symbols
syn keyword satGraphSet  V E A B S C v0 triangles

" Indexed propositional variable family names: e.g. pos[v, i], grid[x, y]
syn match   satVarName   "\<[A-Za-z_]\w*\ze\s*\["

" Symbolic operators
syn match   satArrow     "<=>\|<->\|=>\|->"
syn match   satRange     "\.\."
syn match   satOperator  "==\|!=\|<=\|>=\|<\|>\|/\\\|\\/\|[+\-*/%!~&^\\]"
syn match   satDelimiter "[{}\[\](),;|]"

" Highlight links
hi def link satTodo      Todo
hi def link satComment   Comment
hi def link satString    String
hi def link satNumber    Number
hi def link satDecl      Statement
hi def link satQuant     Keyword
hi def link satAggregate Function
hi def link satLogicOp   Operator
hi def link satKeyword   Conditional
hi def link satBoolean   Boolean
hi def link satBuiltin   Special
hi def link satGraphSet  Type
hi def link satVarName   Identifier
hi def link satArrow     SpecialChar
hi def link satRange     Operator
hi def link satOperator  Operator
hi def link satDelimiter Delimiter

let b:current_syntax = "sat"
