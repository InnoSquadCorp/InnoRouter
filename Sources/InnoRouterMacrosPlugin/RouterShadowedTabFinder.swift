// MARK: - RouterShadowedTabFinder.swift
// InnoRouterMacrosPlugin - W013 finder for SwiftUI `Tab` calls the generated `Tab` shadows
// Copyright © 2026 Inno Squad. All rights reserved.

import SwiftSyntax

/// Collects unqualified `Tab(...)` calls that were written for SwiftUI's tab
/// content but resolve to the generated `Tab` instead.
///
/// The compiler reports such a call as an unrelated-looking `ViewBuilder` or
/// argument error, so the macro names the real cause. Only the shape every
/// SwiftUI `Tab` initializer has is flagged: a content closure, written as a
/// trailing closure or a `content:` argument. Any other call, such as
/// `Tab(rawValue:)` or an initializer an extension adds to the generated
/// type, is a legitimate use of that type and is left alone, as is member
/// access such as `Tab.home`.
///
/// An initializer with a content closure that an extension adds to the
/// generated type has the same shape and is reported too; `Self.Tab(...)`
/// names the generated type without the warning.
///
/// The walk stops wherever `Tab` is given another meaning (a nested type, a
/// function body, or a closure that declares its own `Tab` type, function, or
/// value, a nested enum with a case named `Tab`, or a type, function,
/// initializer, or subscript with a generic parameter named `Tab`) and at a
/// nested tab router, whose own expansion reports the calls it contains.
///
/// A `Tab` that a nested type inherits, from a protocol extension, a
/// superclass, or an extension written elsewhere, is outside the syntax this
/// walk can see, like one bound by a parameter or a pattern.
final class ShadowedSwiftUITabCallFinder: SyntaxVisitor {
    private(set) var references: [DeclReferenceExprSyntax] = []

    static func references(in enumDecl: EnumDeclSyntax) -> [DeclReferenceExprSyntax] {
        let finder = ShadowedSwiftUITabCallFinder(viewMode: .sourceAccurate)
        finder.walk(enumDecl.memberBlock)
        return finder.references
    }

    override func visit(_ node: FunctionCallExprSyntax) -> SyntaxVisitorContinueKind {
        if let reference = node.calledExpression.as(DeclReferenceExprSyntax.self),
           reference.baseName.text == "Tab",
           node.trailingClosure != nil || node.arguments.contains(where: { $0.label?.text == "content" }) {
            references.append(reference)
        }
        return .visitChildren
    }

    override func visit(_ node: StructDeclSyntax) -> SyntaxVisitorContinueKind {
        continuation(for: node.memberBlock, genericParameters: node.genericParameterClause)
    }

    override func visit(_ node: ClassDeclSyntax) -> SyntaxVisitorContinueKind {
        continuation(for: node.memberBlock, genericParameters: node.genericParameterClause)
    }

    override func visit(_ node: ActorDeclSyntax) -> SyntaxVisitorContinueKind {
        continuation(for: node.memberBlock, genericParameters: node.genericParameterClause)
    }

    override func visit(_ node: EnumDeclSyntax) -> SyntaxVisitorContinueKind {
        let generatesOwnTab = node.memberBlock.members.contains { member in
            member.decl.as(EnumCaseDeclSyntax.self)?.attributes.contains { attribute in
                attribute.as(AttributeSyntax.self).flatMap(attributeBaseName) == "TabItem"
            } ?? false
        }
        return generatesOwnTab
            ? .skipChildren
            : continuation(for: node.memberBlock, genericParameters: node.genericParameterClause)
    }

    /// A generic parameter named `Tab` is the meaning of `Tab` in the whole
    /// declaration: its signature and its body.
    override func visit(_ node: FunctionDeclSyntax) -> SyntaxVisitorContinueKind {
        declaresTab(node.genericParameterClause) ? .skipChildren : .visitChildren
    }

    override func visit(_ node: InitializerDeclSyntax) -> SyntaxVisitorContinueKind {
        declaresTab(node.genericParameterClause) ? .skipChildren : .visitChildren
    }

    override func visit(_ node: SubscriptDeclSyntax) -> SyntaxVisitorContinueKind {
        declaresTab(node.genericParameterClause) ? .skipChildren : .visitChildren
    }

    /// Every body is a statement list: functions, closures, and accessors.
    override func visit(_ node: CodeBlockItemListSyntax) -> SyntaxVisitorContinueKind {
        rebindsTab(node.map { Syntax($0.item) }) ? .skipChildren : .visitChildren
    }

    /// Skips a type whose generic parameters or own members give `Tab`
    /// another meaning.
    private func continuation(
        for members: MemberBlockSyntax,
        genericParameters: GenericParameterClauseSyntax?
    ) -> SyntaxVisitorContinueKind {
        declaresTab(genericParameters) || rebindsTab(members.members.map { Syntax($0.decl) })
            ? .skipChildren
            : .visitChildren
    }

    private func declaresTab(_ genericParameters: GenericParameterClauseSyntax?) -> Bool {
        genericParameters?.parameters.contains { $0.name.text == "Tab" } ?? false
    }

    /// Whether one of `declarations` declares the name `Tab`: a type, a
    /// type alias, a function, an enum case, or a value such as a stored
    /// closure.
    private func rebindsTab(_ declarations: [Syntax]) -> Bool {
        declarations.contains { (declaration: Syntax) -> Bool in
            // A declaration inside any `#if` clause may be the active one;
            // the macro cannot evaluate build conditions, so it assumes so.
            if let conditional = declaration.as(IfConfigDeclSyntax.self) {
                return conditional.clauses.contains { clause in
                    switch clause.elements {
                    case .decls(let members): rebindsTab(members.map { Syntax($0.decl) })
                    case .statements(let items): rebindsTab(items.map { Syntax($0.item) })
                    default: false
                    }
                }
            }
            if let variable = declaration.as(VariableDeclSyntax.self) {
                return variable.bindings.contains {
                    $0.pattern.as(IdentifierPatternSyntax.self)?.identifier.text == "Tab"
                }
            }
            // Inside the enum that declares it, `Tab(...)` builds the case.
            if let enumCase = declaration.as(EnumCaseDeclSyntax.self) {
                return enumCase.elements.contains { $0.name.text == "Tab" }
            }
            // An optional chain of these casts is too much for the Swift 6.2 type
            // checker. A declaration has one kind, so at most one is non-nil.
            let names: [TokenSyntax?] = [
                declaration.as(TypeAliasDeclSyntax.self)?.name,
                declaration.as(StructDeclSyntax.self)?.name,
                declaration.as(ClassDeclSyntax.self)?.name,
                declaration.as(EnumDeclSyntax.self)?.name,
                declaration.as(ActorDeclSyntax.self)?.name,
                declaration.as(FunctionDeclSyntax.self)?.name,
            ]
            return names.contains { $0?.text == "Tab" }
        }
    }
}
